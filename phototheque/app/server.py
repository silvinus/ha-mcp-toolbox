"""Photo library for Home Assistant: drop zone, sync with the NAS, sorting by the PC, viewer and TV slideshow."""
import asyncio
import gzip
import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath

import aiohttp
from aiohttp import web

from edits import Edits
import memories
from nas import Nas, NasError
from search import Search, Unavailable
from sensors import EVENTS, Publisher
from store import MEDIA, VIDEOS, Store, clean_name

log = logging.getLogger("phototheque")

ROOT = Path(os.environ.get("ROOT_DIR", "/share/phototheque"))
DATA = Path(os.environ.get("DATA_DIR", "/data"))
API_URL = os.environ.get("API_URL", "http://supervisor/core/api")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
PORT, LAN_PORT = int(os.environ.get("PORT", 8099)), int(os.environ.get("LAN_PORT", 8098))
ALLOWED_IP = os.environ.get("ALLOWED_IP", "172.30.32.2")  # HA ingress
HERE = Path(__file__).parent

CHUNK = 8 << 20
MAX_FILE = 20 << 30
MIN_FREE = 10 << 30
CACHE_MAX = 5 << 30
PC_ALIVE_S = 150
OLD_NEWS_S = 12 * 3600
LIST_EVERY_S = 3600  # reading the folders wakes the disk of the NAS
SHA1 = re.compile(r"[0-9a-f]{40}")
KINDS = ("thumb", "view")
CAST_APP = "CC1AD845"  # the plain media receiver that shows our pictures
TV_VIDEOS = {".mp4", ".m4v"}  # what this receiver can play
TV_VIDEO_MAX_S = 180


class App:
    def __init__(self, options, nas=None):
        self.opt = options
        self.store = Store(ROOT)
        self.edits = Edits(self.store.db)
        for name in ("uploads", "cache", *KINDS):
            (ROOT / name).mkdir(parents=True, exist_ok=True)
        self.nas = nas or Nas(options.get("nas_host") or "", options.get("nas_user") or "root", DATA)
        self.nas_online, self.nas_seen, self.nas_error = False, None, None
        self.listed_mark = ROOT / "listed"  # its date is the last complete listing, kept across restarts
        self.listed = self.listed_mark.stat().st_mtime if self.listed_mark.exists() else 0.0
        self.nas_status, self.status_read = {}, 0.0
        self.pc_seen, self.pc_job = None, None
        self.publisher, self.publishing, self.news = Publisher(self.mqtt_credentials), asyncio.Lock(), []
        self.report_file = ROOT / "agent-report.json"
        self.agent = json.loads(self.report_file.read_text(encoding="utf-8")) if self.report_file.exists() else None
        self.listed_ok = False  # a listing succeeded since the NAS came on
        self.wake = asyncio.Event()
        self.library, self.library_tag = None, None
        self.memory, self.memory_key = None, None
        self.search = Search(ROOT)
        self.uploads, self.fetching = {}, {}
        self.tv, self.tv_task = None, None
        self.session = None
        key = DATA / "tv_key"
        if not key.exists():
            key.write_text(secrets.token_urlsafe(24))
        self.tv_key = key.read_text().strip()

    # ----- NAS -----

    async def nas_loop(self):
        while True:
            try:
                await self.nas_round()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.nas_error = str(error) or type(error).__name__
                log.warning("NAS : %s", self.nas_error)
            await self.publish()
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), 60)
            except asyncio.TimeoutError:
                pass

    async def nas_round(self):
        if not self.nas.configured:
            return
        was = self.nas_online
        self.nas_online = await self.nas.reachable()
        if self.nas_online != was:
            log.info("NAS %s", "allumé" if self.nas_online else "éteint")
        if not self.nas_online:
            self.nas_error, self.listed_ok = None, False
            return
        self.nas_seen, failure = time.time(), None
        for row in self.store.to_send():
            path = row["path"]
            try:
                answer = await self.nas.put(self.store.local_file(row["sha1"]), path, row["md5"], row["mtime"])
            except (NasError, OSError, asyncio.TimeoutError) as error:
                failure = f"{path} : {error or 'pas de réponse'}"
                if await self.nas.reachable():
                    continue  # one bad photo must not hold back the others
                raise NasError(failure) from error
            if answer == "DIFFERENT":
                log.info("Nom déjà pris sur le NAS, renommée : %s", self.store.rename(path, row["sha1"]))
                self.wake.set()
                continue
            self.store.sent(path)
            log.info("Envoyée sur le NAS : %s", path)
        if not was or time.time() - self.status_read > LIST_EVERY_S:
            try:
                self.nas_status = await self.nas.status()
                self.status_read = time.time()
            except (NasError, asyncio.TimeoutError) as error:
                log.warning("État du NAS non lu : %s", error)
        if not self.listed_ok or time.time() - self.listed > LIST_EVERY_S:
            warning = self.store.nas_listing(await self.nas.list())
            self.listed, self.library, self.listed_ok = time.time(), None, True
            self.nas_error = warning
            if not warning:
                self.listed_mark.touch()
            if warning:
                log.warning(warning)
            return
        if failure or not (self.nas_error and "disparu" in self.nas_error):
            self.nas_error = failure and f"Envoi impossible : {failure}"

    # ----- Home Assistant -----

    async def ha(self, method, path, body=None):
        async with self.session.request(method, API_URL + path, json=body, headers={"Authorization": f"Bearer {TOKEN}"},
                                        timeout=aiohttp.ClientTimeout(total=30)) as answer:
            answer.raise_for_status()
            return await answer.json(content_type=None)

    def state(self):
        now, counts, snapshot = time.time(), self.store.counts(), ROOT / "snapshot.db"
        pc = self.pc_seen is not None and now - self.pc_seen < PC_ALIVE_S
        return {
            **counts, "nas": self.nas_online, "nas_configured": self.nas.configured, "nas_seen": self.nas_seen,
            "nas_error": self.nas_error, "pc": pc, "pc_configured": bool(self.opt.get("pc_token")), "pc_seen": self.pc_seen,
            "pc_job": self.pc_job if pc else None, "agent": self.agent, "up_to_date": bool(self.listed) and not (counts["to_send"] or counts["to_sort"]),
            "sorted_at": snapshot.stat().st_mtime if snapshot.exists() else None, "listed_at": self.listed or None, "nas_status": self.nas_status,
            "free": shutil.disk_usage(ROOT).free, "tv": self.tv,
        }

    def memories_of_today(self):
        """The photos of this day in the other years, or None. Kept until the day or the library changes."""
        file, today = ROOT / "snapshot.db", datetime.now().date()
        if not file.exists():
            return None
        thrown = set()
        for edit in self.edits.list():
            if edit["state"] != "refused" and edit["kind"] in ("throw", "restore"):
                (thrown.update if edit["kind"] == "throw" else thrown.difference_update)(edit["photos"])
        key = (today, file.stat().st_mtime_ns, frozenset(thrown))
        if key != self.memory_key:
            self.memory, self.memory_key = memories.of_day(file, today, thrown), key
        return self.memory

    async def order(self, topic, text):
        """Asked by Home Assistant over MQTT: show the memories of the day on this screen."""
        found = self.memories_of_today()
        if not found:
            log.info("Pas de souvenir aujourd'hui, rien à montrer")
            return
        try:
            await self.start_tv(text, found["photos"], 10)
        except web.HTTPException as error:
            log.warning("Souvenirs non lancés : %s", error.text)

    async def mqtt_credentials(self):
        """The broker of Home Assistant, given by the Supervisor."""
        try:
            async with self.session.get("http://supervisor/services/mqtt", headers={"Authorization": f"Bearer {TOKEN}"},
                                        timeout=aiohttp.ClientTimeout(total=10)) as answer:
                return (await answer.json())["data"] if answer.status == 200 else None
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError):
            return None

    async def publish(self):
        try:
            async with self.publishing:
                found = self.memories_of_today()
                picture = found and ROOT / "view" / found["cover"][:2] / f"{found['cover']}.jpg"
                await self.publisher.publish({**self.state(), "memories": found}, self.nas_status, picture)
                while self.news and self.publisher.client:
                    self.publisher.fire(self.news.pop(0))
        except Exception as error:
            log.warning("Capteurs non publiés : %s", error or type(error).__name__)

    # ----- library shown by the viewer -----

    def build_library(self):
        """Compact description of the sorted photos, compressed once and served as is."""
        file = ROOT / "snapshot.db"
        photos, people, index, check, dark, undo, stories, junk, thrown = [], [], {}, [], [], None, [], {}, []
        if file.exists():
            missing = self.store.missing()
            with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
                for sha1, path, taken, sure, album, place, group, best, black in db.execute(
                        "SELECT sha1, path, taken_at, sure, album, place, burst, best, dark FROM photos ORDER BY taken_at, path"):
                    if path in missing or sha1 in index:
                        continue
                    index[sha1] = len(photos)
                    photos.append([sha1, taken, sure, album, place, group, best,
                                   int(PurePosixPath(path).suffix.lower() in VIDEOS), path])
                    if black:
                        dark.append(index[sha1])
                for ident, name, ref in db.execute("SELECT id, name, ref FROM people ORDER BY name"):
                    on = sorted({index[r[0]] for r in db.execute("SELECT sha1 FROM presence WHERE person=?", (ident,)) if r[0] in index})
                    if on:
                        people.append({"id": ident, "name": name, "ref": ref, "photos": on})
                    ask = [index[r[0]] for r in db.execute("SELECT sha1 FROM to_check WHERE person=?", (ident,)) if r[0] in index]
                    if ask:
                        check.append({"ref": ref, "photos": sorted(set(ask))})
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='stories'").fetchone():  # sent by a recent agent only
                    for ident, key, title, first, last, cover, state, total in db.execute("SELECT id, key, title, first, last, cover, state, total FROM stories ORDER BY first DESC, id"):
                        chosen = [[index[r[0]], *r[1:]] for r in db.execute("SELECT sha1, caption, own, x, y FROM story_photos WHERE story=? ORDER BY n", (ident,)) if r[0] in index]
                        if chosen:
                            stories.append({"key": key, "title": title, "first": first, "last": last, "cover": index.get(cover, chosen[0][0]), "state": state, "total": total, "photos": chosen})
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='junk'").fetchone():
                    for sha1, kind in db.execute("SELECT sha1, kind FROM junk"):
                        if sha1 in index:
                            junk.setdefault(kind, []).append(index[sha1])
                    for of_kind in junk.values():
                        of_kind.sort()
                    thrown = [[r[0], r[1], r[2]] for r in db.execute("SELECT sha1, taken_at, path FROM bin ORDER BY taken_at, path") if r[0] not in index]
                undo = next(({"edit": r[0], "label": r[1]} for r in db.execute("SELECT id, label FROM last_edit")), None)
        raw = json.dumps({"photos": photos, "people": people, "check": check, "dark": dark, "undo": undo, "stories": stories, "junk": junk, "bin": thrown}, ensure_ascii=False).encode()
        self.library, self.library_tag = gzip.compress(raw, 5), f'"{hashlib.sha1(raw).hexdigest()}"'

    def path_of(self, sha1):
        """(path, bytes, local) of a photo of the library."""
        row = self.store.db.execute("SELECT path, bytes, local FROM files WHERE sha1=? AND local=1", (sha1,)).fetchone()
        if row:
            return tuple(row)
        file = ROOT / "snapshot.db"
        if file.exists():
            with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
                row = db.execute("SELECT path, bytes FROM photos WHERE sha1=?", (sha1,)).fetchone()
                if not row and db.execute("SELECT 1 FROM sqlite_master WHERE name='bin'").fetchone():
                    row = db.execute("SELECT path, bytes FROM bin WHERE sha1=?", (sha1,)).fetchone()
            if row:
                return (*row, 0)
        raise web.HTTPNotFound(text="Photo inconnue.")

    async def original(self, sha1):
        """A file on the Pi holding the original, fetched from the NAS when needed."""
        path, size, local = self.path_of(sha1)
        if local:
            return self.store.local_file(sha1), path
        cached = ROOT / "cache" / sha1
        if not cached.exists():
            if not self.nas_online:
                raise web.HTTPServiceUnavailable(text="Le NAS est éteint : l'original n'est pas disponible.")
            async with self.fetching.setdefault(sha1, asyncio.Lock()):
                if not cached.exists():
                    self.trim_cache(size)
                    partial, digest = cached.with_suffix(".partial"), hashlib.sha1()
                    try:
                        with partial.open("wb") as out:
                            async for block in self.nas.get(path):
                                digest.update(block)
                                out.write(block)
                        if digest.hexdigest() != sha1:
                            raise web.HTTPBadGateway(text="Le fichier du NAS a changé depuis le tri.")
                        partial.replace(cached)
                    except NasError as error:
                        raise web.HTTPBadGateway(text=f"NAS : {error}") from error
                    finally:
                        partial.unlink(missing_ok=True)
            self.fetching.pop(sha1, None)
        os.utime(cached)
        return cached, path

    @staticmethod
    def trim_cache(room):
        files = sorted((ROOT / "cache").iterdir(), key=lambda f: f.stat().st_mtime)
        total = sum(f.stat().st_size for f in files) + room
        for file in files:
            if total <= CACHE_MAX:
                break
            total -= file.stat().st_size
            file.unlink(missing_ok=True)

    # ----- pages for Home Assistant (ingress) -----

    async def index(self, request):
        return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})

    async def script(self, request):
        return web.FileResponse(HERE / request.match_info["file"], headers={"Cache-Control": "no-cache"})

    async def api_others(self, request):
        """Photos suggested in place of one photo of a suggested album."""
        file, found = ROOT / "snapshot.db", []
        if file.exists():
            with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='story_others'").fetchone():
                    found = db.execute("SELECT other, reason FROM story_others JOIN stories ON id=story WHERE key=? AND sha1=? ORDER BY n", (request.query["story"], request.query["photo"])).fetchall()
        return web.json_response(found)

    async def api_state(self, request):
        return web.json_response({**self.state(), "waiting": self.store.waiting(), "edits": self.edits.list()})

    async def edit(self, request):
        try:
            self.edits.add(await request.json())
        except OverflowError:
            raise web.HTTPTooManyRequests(text="Trop de réponses attendent déjà le PC : allume-le d'abord.")
        return web.json_response({"edits": self.edits.list()})

    async def edit_cancel(self, request):
        gone = self.edits.cancel(request.match_info["id"])
        return web.json_response({"cancelled": gone, "edits": self.edits.list()})

    async def api_search(self, request):
        """An empty text only wakes the search up, while the user is typing."""
        text = str((await request.json())["text"]).strip()[:200]
        try:
            if not text:
                await self.search.warm()
                return web.json_response({})
            return web.json_response(await self.search.find(text))
        except Unavailable as error:
            raise web.HTTPServiceUnavailable(text=str(error))

    async def api_library(self, request):
        if self.library is None:
            self.build_library()
        headers = {"ETag": self.library_tag, "Cache-Control": "no-cache"}
        if request.headers.get("If-None-Match") == self.library_tag:
            return web.Response(status=304, headers=headers)
        return web.Response(body=self.library, content_type="application/json", headers={**headers, "Content-Encoding": "gzip"})

    async def image(self, request):
        kind, sha1 = request.match_info["kind"], request.match_info["sha1"]
        file = ROOT / kind / sha1[:2] / f"{sha1}.jpg"
        if not file.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(file, headers={"Cache-Control": "private, max-age=31536000, immutable", "Content-Type": "image/jpeg"})

    async def face(self, request):
        file = ROOT / "snapshot.db"
        if file.exists():
            with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
                row = db.execute("SELECT face FROM people WHERE id=?", (int(request.match_info["id"]),)).fetchone()
            if row and row[0]:
                return web.Response(body=row[0], content_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
        raise web.HTTPNotFound()

    async def api_original(self, request):
        file, path = await self.original(request.match_info["sha1"])
        kinds = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".png": "image/png", ".webp": "image/webp", ".heic": "image/heic"}
        name = PurePosixPath(path).name.encode("ascii", "replace").decode().replace('"', "_").replace("?", "_")
        how = "attachment" if "dl" in request.query else "inline"
        return web.FileResponse(file, headers={
            "Content-Type": kinds.get(PurePosixPath(path).suffix.lower(), "application/octet-stream"),
            "Content-Disposition": f'{how}; filename="{name}"', "X-Content-Type-Options": "nosniff"})

    # ----- drop zone: small chunks, so that a phone that loses the network resumes where it was -----

    async def upload_start(self, request):
        body = await request.json()
        name, size = clean_name(body["name"]), int(body["size"])
        if PurePosixPath(name).suffix.lower() not in MEDIA:
            raise web.HTTPUnsupportedMediaType(text="Ce type de fichier n'est pas une photo ou une vidéo connue.")
        if not 0 < size <= MAX_FILE:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_FILE, actual_size=size, text="Fichier vide ou trop gros.")
        if shutil.disk_usage(ROOT).free - size < MIN_FREE:
            raise web.HTTPInsufficientStorage(text="Plus assez de place sur le Pi.")
        modified = min(max(int(body.get("modified") or 0) // 1000, 0), int(time.time())) or int(time.time())
        album = clean_name(body.get("album") or "") or datetime.fromtimestamp(modified).strftime("%Y-%m")
        ident = secrets.token_hex(16)
        folder = "/".join(filter(None, (clean_name(p) for p in (self.opt.get("drop_folder") or "").split("/"))))
        self.uploads[ident] = {"path": "/".join(filter(None, (folder, album, name))), "size": size, "mtime": modified, "busy": False}
        (ROOT / "uploads" / ident).touch()
        return web.json_response({"id": ident, "chunk": CHUNK})

    def _upload(self, request):
        ident = request.match_info["id"]
        if ident not in self.uploads:
            raise web.HTTPGone(text="Envoi interrompu : recommence cette photo.")
        return ident, self.uploads[ident], ROOT / "uploads" / ident

    async def upload_chunk(self, request):
        ident, upload, file = self._upload(request)
        offset, have = int(request.query["offset"]), file.stat().st_size
        if upload["busy"] or offset != have:  # the page asks again from what was really received
            return web.json_response({"received": have}, status=409)
        upload["busy"] = True
        try:
            with file.open("r+b") as out:
                out.seek(offset)
                async for block in request.content.iter_chunked(1 << 18):
                    have += len(block)
                    if have > upload["size"] or have - offset > CHUNK:
                        out.truncate(offset)
                        raise web.HTTPBadRequest(text="Envoi incohérent.")
                    out.write(block)
        finally:
            upload["busy"] = False
        return web.json_response({"received": have})

    async def upload_finish(self, request):
        ident, upload, file = self._upload(request)
        if upload["busy"] or file.stat().st_size != upload["size"]:
            return web.json_response({"received": file.stat().st_size}, status=409)
        upload["busy"] = True

        def digests():
            sha1, md5 = hashlib.sha1(), hashlib.md5()
            with file.open("rb") as source:
                while block := source.read(1 << 20):
                    sha1.update(block)
                    md5.update(block)
            return sha1.hexdigest(), md5.hexdigest()

        sha1, md5 = await asyncio.to_thread(digests)
        self.uploads.pop(ident, None)
        if existing := self.already_there(sha1):
            file.unlink(missing_ok=True)
            return web.json_response({"already": existing})
        path = self.store.drop(file, upload["path"], sha1, md5, upload["mtime"])
        log.info("Photo reçue : %s", path)
        self.wake.set()
        return web.json_response({"path": path})

    def already_there(self, sha1):
        if path := self.store.known(sha1):
            return path
        try:
            path = self.path_of(sha1)[0]
        except web.HTTPNotFound:
            return None
        return None if path in self.store.missing() else path

    def clean_uploads(self):
        for file in (ROOT / "uploads").iterdir():
            if file.name not in self.uploads or time.time() - file.stat().st_mtime > 86400:
                self.uploads.pop(file.name, None)
                file.unlink(missing_ok=True)

    async def nas_key(self, request):
        return web.json_response({"key": await self.nas.public_key()})

    # ----- TV slideshow -----

    async def players(self, request):
        template = ("{% set n = namespace(l=[]) %}{% for e in integration_entities('cast') if e.startswith('media_player.') %}"
                    "{% set n.l = n.l + [{'id': e, 'name': state_attr(e, 'friendly_name') or e, 'state': states(e)}] %}{% endfor %}{{ n.l | tojson }}")
        found = await self.ha("POST", "/template", {"template": template})
        return web.json_response(json.loads(found) if isinstance(found, str) else found)

    async def tv_start(self, request):
        body = await request.json()
        await self.start_tv(str(body["player"]), body["photos"], int(body.get("seconds", 10)), body.get("shuffle"))
        return web.json_response(self.tv)

    async def start_tv(self, player, photos, seconds, shuffle=False):
        clips = self.clips()
        photos = [s for s in photos if SHA1.fullmatch(str(s)) and (
            clips[s] and self.nas_online if s in clips else (ROOT / "view" / s[:2] / f"{s}.jpg").exists())]
        if not photos or not re.fullmatch(r"media_player\.[a-z0-9_]+", player):
            raise web.HTTPBadRequest(text="Aucune photo à montrer sur cet écran.")
        base = (self.opt.get("lan_url") or "").rstrip("/")
        if not base:
            raise web.HTTPConflict(text="Indique l'adresse du Pi (lan_url) dans les options de l'app.")
        if shuffle:
            random.shuffle(photos)
        await self.stop_tv()
        self.tv = {"player": player, "position": 0, "total": len(photos)}
        self.tv_task = asyncio.create_task(self.run_tv(player, photos, min(max(seconds, 5), 120), base, clips))

    @staticmethod
    def clips():
        """The videos of the library, and whether the TV can play them."""
        file = ROOT / "snapshot.db"
        if not file.exists():
            return {}
        with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
            kinds = ((sha1, PurePosixPath(path).suffix.lower()) for sha1, path in db.execute("SELECT sha1, path FROM photos"))
            return {sha1: kind in TV_VIDEOS for sha1, kind in kinds if kind in VIDEOS}

    async def clip_end(self, player):
        """Waits for the end of the video; a long one is cut, one that does not start is skipped."""
        start, playing = time.time(), False
        while time.time() - start < TV_VIDEO_MAX_S:
            await asyncio.sleep(3)
            state = await self.ha("GET", f"/states/{player}")
            if state.get("attributes", {}).get("app_id") != CAST_APP and (playing or time.time() - start > 20):
                return  # the main loop sees that somebody took the screen
            if state.get("state") in ("playing", "buffering", "paused"):
                playing = True
            elif playing or time.time() - start > 20:
                return

    async def run_tv(self, player, photos, seconds, base, clips=()):
        shown = False
        try:
            for number, sha1 in enumerate(photos):
                clip = sha1 in clips
                if clip:  # brought to the Pi while the previous picture is still on the screen
                    try:
                        await self.original(sha1)
                    except (web.HTTPException, OSError) as error:
                        log.info("Vidéo sautée : %s", getattr(error, "text", None) or error)
                        continue
                if shown:
                    attributes = (await self.ha("GET", f"/states/{player}")).get("attributes", {})
                    if attributes.get("app_id") != CAST_APP:
                        log.info("Diaporama arrêté : %s montre autre chose", player)
                        return
                await self.ha("POST", "/services/media_player/play_media", {
                    "entity_id": player, "media_content_type": "video/mp4" if clip else "image/jpeg",
                    "media_content_id": f"{base}/tv/{self.tv_key}/{sha1}.{'mp4' if clip else 'jpg'}"})
                self.tv = {"player": player, "position": number + 1, "total": len(photos)}
                if clip:
                    await self.clip_end(player)
                else:
                    await asyncio.sleep(seconds if shown else seconds + 5)  # the first one also starts the receiver
                shown = True
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("Diaporama interrompu : %s", error or type(error).__name__)
        finally:
            self.tv = None

    async def stop_tv(self, turn_off=False):
        player = self.tv and self.tv["player"]
        if self.tv_task and not self.tv_task.done():
            self.tv_task.cancel()
            await asyncio.gather(self.tv_task, return_exceptions=True)
        self.tv = self.tv_task = None
        if turn_off and player:
            attributes = (await self.ha("GET", f"/states/{player}")).get("attributes", {})
            if attributes.get("app_id") == CAST_APP:
                await self.ha("POST", "/services/media_player/media_stop", {"entity_id": player})

    async def tv_stop(self, request):
        await self.stop_tv(turn_off=True)
        return web.json_response({"stopped": True})

    async def tv_image(self, request):
        if not hmac.compare_digest(request.match_info["key"].encode(), self.tv_key.encode()):
            raise web.HTTPNotFound()
        request.match_info["kind"] = "view"
        return await self.image(request)

    async def tv_video(self, request):
        if not hmac.compare_digest(request.match_info["key"].encode(), self.tv_key.encode()):
            raise web.HTTPNotFound()
        file, path = await self.original(request.match_info["sha1"])
        if PurePosixPath(path).suffix.lower() not in TV_VIDEOS:
            raise web.HTTPNotFound()
        return web.FileResponse(file, headers={"Content-Type": "video/mp4"})

    # ----- agent on the PC -----

    async def agent_todo(self, request):
        rows = self.store.to_sort(self.nas_online)
        return web.json_response({"nas": self.nas_online, "todo": [dict(r) for r in rows], "snapshot": (ROOT / "snapshot.db").exists(), "vectors": self.search.tag(), "missing": sorted(self.store.missing())})

    async def agent_edits(self, request):
        return web.json_response({"edits": self.edits.take()})

    async def agent_edits_done(self, request):
        self.edits.done([(str(i), e) for i, e in (await request.json())["results"]])
        return web.json_response({})

    async def agent_hello(self, request):
        self.pc_job = str((await request.json()).get("job") or "")[:200] or None
        await self.publish()
        return web.json_response({})

    async def agent_report(self, request):
        """Diary and progress of the agent. It sends the whole diary each time: only what is new becomes an event."""
        data = await request.json()
        events = [{"id": int(e["id"]), "kind": str(e["kind"]), "title": str(e["title"])[:80], "message": str(e["message"])[:250]} for e in data["events"][-30:]]
        if any(e["kind"] not in EVENTS for e in events):
            raise web.HTTPBadRequest(text="unknown kind of event")
        cloud = {k: float(v) if k in ("checked", "copied") else int(v) for k, v in data["cloud"].items() if k in ("busy", "done", "total", "failed", "checked", "copied")}
        if self.agent is not None:
            last = max((e["id"] for e in self.agent["events"]), default=0)
            self.news += [e for e in events if e["id"] > last and time.time() - e["id"] / 1000 < OLD_NEWS_S]
        self.agent = {"events": events, "problems": [str(p)[:250] for p in data["problems"][:10]], "cloud": cloud}
        partial = self.report_file.with_suffix(".partial")
        partial.write_text(json.dumps(self.agent, ensure_ascii=False), encoding="utf-8")
        partial.replace(self.report_file)
        if data.get("relist"):  # photos were just added to the NAS: no need to wait for the next hourly reading
            self.listed_ok = False
            self.wake.set()
        await self.publish()
        return web.json_response({})

    async def agent_file(self, request):
        path = request.query["path"]
        row = self.store.db.execute("SELECT * FROM files WHERE path=? AND missing=0", (path,)).fetchone()
        if row is None:
            raise web.HTTPNotFound()
        if row["local"]:
            return web.FileResponse(self.store.local_file(row["sha1"]))
        if not self.nas_online:
            raise web.HTTPServiceUnavailable()
        response = web.StreamResponse(headers={"Content-Length": str(row["bytes"])})
        await response.prepare(request)
        async for block in self.nas.get(path):
            await response.write(block)
        await response.write_eof()
        return response

    async def agent_sorted(self, request):
        items = (await request.json())["items"]
        self.store.sorted_by_pc([(str(p), int(b)) for p, b in items])
        self.library = None
        self.wake.set()
        return web.json_response(self.store.counts())

    async def agent_media_list(self, request):
        kind = request.match_info["kind"]
        return web.json_response(await asyncio.to_thread(lambda: [f.stem for f in (ROOT / kind).glob("*/*.jpg")]))

    async def agent_media_put(self, request):
        kind, sha1 = request.match_info["kind"], request.match_info["sha1"]
        body = await request.read()
        if not body.startswith(b"\xff\xd8") or not body.endswith(b"\xff\xd9"):
            raise web.HTTPBadRequest(text="not a complete JPEG")
        file = ROOT / kind / sha1[:2] / f"{sha1}.jpg"
        file.parent.mkdir(exist_ok=True)
        partial = file.with_suffix(f".{secrets.token_hex(4)}")
        partial.write_bytes(body)
        partial.replace(file)
        return web.json_response({})

    async def agent_snapshot(self, request):
        partial = ROOT / "snapshot.partial"
        with partial.open("wb") as out:
            async for block in request.content.iter_chunked(1 << 18):
                out.write(block)
        try:
            with closing(sqlite3.connect(partial)) as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("damaged")
                count = db.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
                db.execute("SELECT sha1, path, bytes, taken_at, sure, album, place, burst, best, dark FROM photos LIMIT 1").fetchone()
                db.execute("SELECT person, sha1 FROM presence LIMIT 1").fetchone()
                db.execute("SELECT id, name, face, ref FROM people LIMIT 1").fetchone()
                db.execute("SELECT person, sha1 FROM to_check LIMIT 1").fetchone()
                db.execute("SELECT id, label FROM last_edit LIMIT 1").fetchone()
        except sqlite3.DatabaseError as error:
            partial.unlink(missing_ok=True)
            raise web.HTTPBadRequest(text=f"snapshot refused: {error}") from error
        partial.replace(ROOT / "snapshot.db")
        self.library = None
        log.info("Tri reçu du PC : %d photos", count)
        return web.json_response({"photos": count})

    async def agent_vectors(self, request):
        """The numbers that describe the photos, for the search."""
        partial, digest = ROOT / "vectors.partial", hashlib.sha1()
        with partial.open("wb") as out:
            async for block in request.content.iter_chunked(1 << 18):
                out.write(block)
                digest.update(block)
        self.search.store(partial, digest.hexdigest())
        return web.json_response({})

    # ----- servers -----

    @web.middleware
    async def ingress_only(self, request, handler):
        if ALLOWED_IP and request.remote != ALLOWED_IP:
            raise web.HTTPForbidden()
        # A page of another site cannot add this header without permission.
        if request.method not in ("GET", "HEAD") and request.headers.get("X-Phototheque") != "1":
            raise web.HTTPForbidden()
        return await self.safe(request, handler)

    @web.middleware
    async def token_only(self, request, handler):
        if not request.path.startswith("/tv/"):
            expected, given = self.opt.get("pc_token") or "", request.headers.get("Authorization", "")
            if len(expected) < 32 or not hmac.compare_digest(given.encode(), f"Bearer {expected}".encode()):
                raise web.HTTPUnauthorized()
            self.pc_seen = time.time()
        return await self.safe(request, handler)

    @staticmethod
    async def safe(request, handler):
        try:
            return await handler(request)
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest(text="Demande invalide.")

    def pages(self):
        app = web.Application(middlewares=[self.ingress_only])
        sha1 = r"{sha1:[0-9a-f]{40}}"
        app.add_routes([
            web.get("/", self.index), web.get("/{file:(?:stories|junk|search)\\.(?:js|css)}", self.script), web.get("/api/others", self.api_others), web.get("/api/state", self.api_state), web.get("/api/library", self.api_library), web.post("/api/search", self.api_search),
            web.get("/{kind:thumb|view}/" + sha1, self.image), web.get(r"/face/{id:\d+}", self.face),
            web.get("/api/original/" + sha1, self.api_original),
            web.post("/api/edits", self.edit), web.post("/api/edits/{id:[0-9a-f]{24}}/cancel", self.edit_cancel),
            web.post("/api/upload", self.upload_start), web.post("/api/upload/{id}", self.upload_chunk),
            web.post("/api/upload/{id}/finish", self.upload_finish), web.post("/api/nas-key", self.nas_key),
            web.get("/api/players", self.players), web.post("/api/tv", self.tv_start), web.post("/api/tv/stop", self.tv_stop)])
        return app

    def lan(self):
        app = web.Application(middlewares=[self.token_only], client_max_size=20 << 20)
        sha1 = r"{sha1:[0-9a-f]{40}}"
        app.add_routes([
            web.get("/tv/{key}/" + sha1 + ".jpg", self.tv_image), web.get("/tv/{key}/" + sha1 + ".mp4", self.tv_video),
            web.get("/agent/todo", self.agent_todo), web.get("/agent/edits", self.agent_edits), web.post("/agent/edits", self.agent_edits_done),
            web.post("/agent/hello", self.agent_hello), web.post("/agent/report", self.agent_report), web.get("/agent/file", self.agent_file),
            web.post("/agent/sorted", self.agent_sorted), web.get("/agent/media/{kind:thumb|view}", self.agent_media_list),
            web.put("/agent/media/{kind:thumb|view}/" + sha1, self.agent_media_put), web.put("/agent/snapshot", self.agent_snapshot), web.put("/agent/vectors", self.agent_vectors)])
        return app

    async def run(self):
        self.clean_uploads()
        self.store.clean()
        self.publisher.listen(asyncio.get_running_loop(), self.order)
        async with aiohttp.ClientSession() as self.session:
            for app, port in ((self.pages(), PORT), (self.lan(), LAN_PORT)):
                runner = web.AppRunner(app, access_log=None)
                await runner.setup()
                await web.TCPSite(runner, port=port).start()
            log.info("Photothèque prête")
            search = asyncio.create_task(self.search.keep_ready(self.session))
            try:
                await self.nas_loop()
            finally:
                search.cancel()
                await self.search.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d/%m %H:%M:%S")
    settings = json.loads((DATA / "options.json").read_text(encoding="utf-8"))
    gate = json.loads(os.environ["NAS_COMMAND"]) if "NAS_COMMAND" in os.environ else None  # tests only
    asyncio.run(App(settings, Nas("", "", DATA, gate) if gate else None).run())
