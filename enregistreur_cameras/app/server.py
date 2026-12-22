"""Camera recorder for Home Assistant: rolling buffer per camera + clips on alert.

The stream comes from HA itself (WebSocket `camera/stream`), so no camera
credentials are needed. Recording only copies packets. Decoding happens for
cameras with `detect: true` (one tiny grey frame per second) and for one frame
when HA cannot give a snapshot.
"""
import asyncio
import json
import logging
import os
import re
import shutil
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import aiohttp
from aiohttp import web

log = logging.getLogger("enregistreur")

ROOT = Path(os.environ.get("ROOT_DIR", "/share/enregistreur_cameras"))
RING, EVENTS, TMP = ROOT / "ring", ROOT / "events", ROOT / "tmp"
OPTIONS = Path(os.environ.get("OPTIONS_PATH", "/data/options.json"))
HA_URL = os.environ.get("HA_URL", "http://homeassistant:8123")
API_URL = os.environ.get("API_URL", "http://supervisor/core/api")
WS_URL = os.environ.get("WS_URL", "ws://supervisor/core/websocket")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
PORT = int(os.environ.get("PORT", "8099"))
ALLOWED_IP = os.environ.get("ALLOWED_IP", "172.30.32.2")  # HA ingress

ALERT_EVENT = "enregistreur_cameras_alerte"
REJECT_PREFIX = "CAMREC_REJETER_"
SEGMENT_S = 10
STALL_S = 60           # no new segment for this long: restart the copy
STREAM_LAG_S = 25      # HLS delay between the scene and the file on disk
MOTION_HOLD_S = 20     # the motion sensor stays on this long after the last motion
REJECTED_KEEP_S = 24 * 3600
MIN_FREE = 5 * 1024**3
ID_RE = re.compile(r"[a-z0-9-]{1,64}")
SEG_FORMAT = "%Y%m%d-%H%M%S"


GRID_W, GRID_H = 80, 44  # size of the frames compared for motion


class MotionDetector:
    """Motion from one tiny grey frame per second. Calibrated on real footage:
    an empty garage stays under 2 % of changed points, a person gives 3 to 50 %."""

    SKIP = 5 * GRID_W     # top rows: the camera prints its clock there
    POINT_DIFF = 20       # grey levels, after removing the overall brightness shift
    MOTION = 0.025        # share of changed points that counts as motion
    LIGHT = 0.60          # above this the light changed or the camera turned
    SETTLE_FRAMES = 5     # ignored after a light change (exposure settles)
    START_FRAMES = 15     # ignored at start (a rebooted camera swings around)

    def __init__(self):
        self.previous, self.quiet, self.hits = None, self.START_FRAMES, deque(maxlen=3)

    def feed(self, frame):
        """True when at least 2 of the last 3 frames moved."""
        frame = frame[self.SKIP:]
        previous, self.previous = self.previous, frame
        if previous is None:
            return False
        diffs = [a - b for a, b in zip(frame, previous)]
        shift = median(diffs)
        changed = sum(abs(d - shift) > self.POINT_DIFF for d in diffs) / len(diffs)
        if changed > self.LIGHT:
            self.quiet = max(self.quiet, self.SETTLE_FRAMES)
            self.hits.clear()
            return False
        if self.quiet:
            self.quiet -= 1
            return False
        self.hits.append(changed >= self.MOTION)
        return sum(self.hits) >= 2


def seg_time(path):
    try:
        return datetime.strptime(path.stem, SEG_FORMAT).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def segments(slug):
    """Finished and current segments of one camera, oldest first: [(start, path)]."""
    found = ((seg_time(p), p) for p in (RING / slug).glob("*.ts"))
    return sorted((t, p) for t, p in found if t is not None)


def pick_segments(all_segments, start, end):
    """Closed segments overlapping [start, end]. The last file is still being written."""
    out = []
    for (t, path), (following, _) in zip(all_segments, all_segments[1:]):
        if t < end and min(following, t + 3 * SEGMENT_S) > start:
            out.append(path)
    return out


async def run_ffmpeg(*args, timeout=180):
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace").strip()[-400:] or "ffmpeg a échoué")


async def build_mp4(paths, dest):
    if not paths:
        raise RuntimeError("aucune image enregistrée sur cette période")
    TMP.mkdir(parents=True, exist_ok=True)
    stamp = f"{dest.stem}-{time.monotonic_ns()}"
    listing, partial = TMP / f"{stamp}.txt", TMP / f"{stamp}.part.mp4"
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in paths), encoding="utf-8")
    try:
        await run_ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing),
                         "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                         "-movflags", "+faststart", str(partial))
        partial.replace(dest)
    finally:
        listing.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)


class HomeAssistant:
    """One WebSocket for commands and events, reconnecting forever."""

    def __init__(self, session, on_event):
        self.session, self.on_event = session, on_event
        self.ws, self.ready = None, asyncio.Event()
        self.next_id, self.pending = 0, {}

    async def run(self):
        while True:
            try:
                await self._connect()
            except asyncio.CancelledError:
                raise
            except Exception as err:
                log.warning("Connexion à Home Assistant perdue : %s", err or type(err).__name__)
            finally:
                self.ready.clear()
                for fut in self.pending.values():
                    if not fut.done():
                        fut.set_exception(ConnectionError("connexion à Home Assistant perdue"))
                self.pending.clear()
            await asyncio.sleep(10)

    async def _connect(self):
        async with self.session.ws_connect(WS_URL, heartbeat=30, max_msg_size=0) as ws:
            self.ws = ws
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": TOKEN})
            if (await ws.receive_json()).get("type") != "auth_ok":
                raise ConnectionError("authentification refusée")
            for event_type in (ALERT_EVENT, "mobile_app_notification_action"):
                self.next_id += 1
                await ws.send_json({"id": self.next_id, "type": "subscribe_events", "event_type": event_type})
            self.ready.set()
            log.info("Connecté à Home Assistant")
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                if data.get("type") == "event":
                    try:
                        self.on_event(data["event"])
                    except Exception:
                        log.exception("Événement ignoré")
                elif data.get("type") == "result":
                    fut = self.pending.pop(data["id"], None)
                    if fut and not fut.done():
                        fut.set_result(data)
                    elif not data.get("success"):
                        log.error("Refus de Home Assistant : %s", data.get("error"))

    async def command(self, **payload):
        await asyncio.wait_for(self.ready.wait(), 30)
        self.next_id += 1
        ident = self.next_id
        fut = self.pending[ident] = asyncio.get_running_loop().create_future()
        try:
            await self.ws.send_json({"id": ident, **payload})
            data = await asyncio.wait_for(fut, 60)
        finally:
            self.pending.pop(ident, None)
        if not data.get("success"):
            raise RuntimeError((data.get("error") or {}).get("message", "commande refusée"))
        return data.get("result")

    async def snapshot(self, entity):
        async with self.session.get(f"{API_URL}/camera_proxy/{entity}", headers=self._auth(),
                                    timeout=aiohttp.ClientTimeout(total=20)) as r:
            body = await r.read()
            if r.status != 200 or not body.startswith(b"\xff\xd8"):
                raise RuntimeError(f"photo indisponible (HTTP {r.status})")
            return body

    async def set_state(self, entity, state, attributes):
        async with self.session.post(f"{API_URL}/states/{entity}", headers=self._auth(),
                                     json={"state": state, "attributes": attributes},
                                     timeout=aiohttp.ClientTimeout(total=20)) as r:
            r.raise_for_status()

    @staticmethod
    def _auth():
        return {"Authorization": f"Bearer {TOKEN}"}


class Camera:
    def __init__(self, conf, ha):
        self.name, self.entity, self.ha = conf["name"], conf["entity"], ha
        self.slug = self.entity.split(".", 1)[1]
        self.dir = RING / self.slug
        self.error = None
        self.detect = bool(conf.get("detect"))
        self.motion, self.last_motion = False, 0.0

    async def publish_motion(self):
        ident = re.sub(r"[^a-z0-9]+", "_", self.slug)
        await self.ha.set_state(f"binary_sensor.enregistreur_mouvement_{ident}", "on" if self.motion else "off", {
            "friendly_name": f"Mouvement {self.name} (image)", "device_class": "motion"})

    async def set_motion(self, motion):
        if motion == self.motion:
            return
        self.motion = motion
        log.info("%s : %s", self.name, "mouvement" if motion else "plus de mouvement")
        try:
            await self.publish_motion()
        except Exception as err:
            log.warning("Mouvement non transmis à Home Assistant : %s", err or type(err).__name__)

    async def _watch(self, stdout):
        detector = MotionDetector()
        try:
            while True:
                if detector.feed(await stdout.readexactly(GRID_W * GRID_H)):
                    self.last_motion = time.time()
                    await self.set_motion(True)
                elif self.motion and time.time() - self.last_motion > MOTION_HOLD_S:
                    await self.set_motion(False)
        except asyncio.IncompleteReadError:
            pass  # ffmpeg stopped: _copy restarts it
        finally:
            await self.set_motion(False)

    def last_segment(self):
        found = segments(self.slug)
        return found[-1][0] if found else None

    def is_recording(self):
        last = self.last_segment()
        return last is not None and time.time() - last < STALL_S

    async def run(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        wait = 5
        while True:
            started = time.time()
            try:
                if shutil.disk_usage(ROOT).free < MIN_FREE:
                    raise RuntimeError("moins de 5 Go libres sur le disque")
                await self._copy()
            except asyncio.CancelledError:
                raise
            except Exception as err:
                self.error = str(err) or type(err).__name__
                log.warning("%s : %s", self.name, self.error)
            wait = 5 if time.time() - started > 300 else min(wait * 2, 120)
            await asyncio.sleep(wait)

    async def _copy(self):
        url = (await self.ha.command(type="camera/stream", entity_id=self.entity))["url"]
        watch = ("-map", "0:v:0", "-an", "-vf",
                 f"select='isnan(prev_selected_t)+gte(abs(t-prev_selected_t),1)',"
                 f"scale={GRID_W}:{GRID_H}:flags=area,format=gray",
                 "-fps_mode", "passthrough", "-threads", "1", "-f", "rawvideo", "pipe:1") if self.detect else ()
        proc = await asyncio.create_subprocess_exec(
            FFMPEG, "-hide_banner", "-loglevel", "error", "-live_start_index", "-1",
            "-i", url if url.startswith("http") else HA_URL + url,
            "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
            "-f", "segment", "-segment_time", str(SEGMENT_S), "-segment_format", "mpegts",
            "-strftime", "1", (self.dir / f"{SEG_FORMAT}.ts").as_posix(), *watch,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE if self.detect else asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, env={**os.environ, "TZ": "UTC0"})
        started, tail = time.time(), []
        log.info("%s : enregistrement lancé", self.name)

        async def read_errors():
            async for line in proc.stderr:
                # The stream address holds an access token: never log it.
                tail.append(re.sub(r"/api/hls/\S+", "/api/hls/…", line.decode(errors="replace").strip()))
                del tail[:-3]

        readers = [asyncio.create_task(read_errors())]
        if self.detect:
            readers.append(asyncio.create_task(self._watch(proc.stdout)))
        try:
            while proc.returncode is None:
                try:
                    await asyncio.wait_for(asyncio.shield(proc.wait()), 5)
                except asyncio.TimeoutError:
                    pass
                last = self.last_segment() or 0
                if last >= started - 1:
                    self.error = None
                if self.detect and readers[1].done() and proc.returncode is None:
                    raise RuntimeError("la détection de mouvement s'est arrêtée")
                if time.time() - max(last, started) > STALL_S:
                    raise RuntimeError("le flux n'avance plus, je le relance")
                if shutil.disk_usage(ROOT).free < MIN_FREE:
                    raise RuntimeError("moins de 5 Go libres sur le disque")
            raise RuntimeError("flux coupé " + " | ".join(tail))
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            for task in readers:
                task.cancel()
            await asyncio.gather(*readers, return_exceptions=True)


class Recorder:
    def __init__(self, options):
        self.opt = options
        self.before = options.get("before_minutes", 2) * 60
        self.after = options.get("after_minutes", 8) * 60
        # The buffer must outlive a whole clip, whatever the options say.
        self.ring_s = max(options.get("ring_minutes", 30) * 60, self.before + self.after + 300)
        self.keep_s = options.get("keep_days", 30) * 86400
        self.ha, self.cameras, self.tasks = None, [], set()
        self.lock = asyncio.Lock()

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)

        def done(t):
            self.tasks.discard(t)
            if not t.cancelled() and t.exception():
                log.error("Tâche en échec", exc_info=t.exception())
        task.add_done_callback(done)

    # ----- events on disk -----

    @staticmethod
    def load(ident):
        if not ID_RE.fullmatch(ident):
            return None
        try:
            return json.loads((EVENTS / ident / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @staticmethod
    def save(meta):
        folder = EVENTS / meta["id"]
        partial = folder / "meta.tmp"
        partial.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        partial.replace(folder / "meta.json")

    def update(self, ident, **changes):
        """Re-read before writing: the clip task and the page both edit an event."""
        meta = self.load(ident)
        if meta is None:
            return None
        meta.update(changes)
        self.save(meta)
        return meta

    def all_events(self):
        metas = (self.load(p.name) for p in EVENTS.iterdir() if p.is_dir())
        return sorted((m for m in metas if m), key=lambda m: m["time"], reverse=True)

    # ----- alerts -----

    def on_event(self, event):
        data = event.get("data") or {}
        if event.get("event_type") == ALERT_EVENT:
            self.start_event(str(data.get("camera", "")), str(data.get("id", "")))
        elif str(data.get("action", "")).startswith(REJECT_PREFIX):
            ident = data["action"][len(REJECT_PREFIX):]
            if self.update(ident, rejected=time.time()):
                log.info("%s rejeté depuis la notification", ident)
                self.spawn(self.publish())

    def start_event(self, entity, ident):
        camera = next((c for c in self.cameras if c.entity == entity), None)
        if camera is None or not ID_RE.fullmatch(ident):
            log.error("Alerte ignorée : caméra « %s » ou identifiant « %s » non valide", entity, ident)
            return
        if (EVENTS / ident).exists():
            return
        (EVENTS / ident).mkdir(parents=True)
        self.save({"id": ident, "camera": camera.slug, "name": camera.name, "time": time.time(),
                   "state": "recording", "seen": False, "rejected": None, "error": None})
        log.info("Alerte %s : clip en cours", ident)
        self.spawn(self.photo(ident, camera))
        self.spawn(self.finish(ident))
        self.spawn(self.publish())

    async def photo(self, ident, camera):
        dest = EVENTS / ident / "photo.jpg"
        try:
            dest.write_bytes(await self.ha.snapshot(camera.entity))
            return
        except Exception as err:
            log.info("%s : %s, image reprise dans la vidéo", camera.name, err or type(err).__name__)
        meta = self.load(ident)
        await asyncio.sleep(STREAM_LAG_S)
        found = pick_segments(segments(camera.slug), meta["time"], meta["time"] + STREAM_LAG_S)
        if found and dest.parent.exists():
            await run_ffmpeg("-i", str(found[-1]), "-frames:v", "1", "-q:v", "3", str(dest), timeout=30)

    def window(self, meta):
        return meta["time"] - self.before, meta["time"] + self.after

    async def finish(self, ident):
        meta = self.load(ident)
        start, end = self.window(meta)
        await asyncio.sleep(max(0, end + STREAM_LAG_S - time.time()))
        if not (EVENTS / ident).exists():
            return
        try:
            async with self.lock:
                await build_mp4(pick_segments(segments(meta["camera"]), start, end), EVENTS / ident / "clip.mp4")
            self.update(ident, state="ready")
            log.info("Clip %s prêt", ident)
        except Exception as err:
            log.error("Clip %s : %s", ident, err)
            self.update(ident, state="error", error=str(err))
        await self.publish()

    # ----- housekeeping -----

    def cleanup(self):
        now = time.time()
        for folder in RING.iterdir():
            for t, path in segments(folder.name):
                if t < now - self.ring_s:
                    path.unlink(missing_ok=True)
        for path in TMP.iterdir():
            if path.stat().st_mtime < now - 3600:
                path.unlink(missing_ok=True)
        for meta in self.all_events():
            expired = meta["time"] < now - self.keep_s
            if expired or (meta["rejected"] and meta["rejected"] < now - REJECTED_KEEP_S):
                shutil.rmtree(EVENTS / meta["id"], ignore_errors=True)

    async def publish(self):
        todo = [m for m in self.all_events() if not m["seen"] and not m["rejected"]]
        try:
            await self.ha.set_state("sensor.enregistreur_cameras", len(todo), {
                "friendly_name": "Clips caméras à voir", "icon": "mdi:cctv", "unit_of_measurement": "clips",
                "cameras": {c.name: "enregistre" if c.is_recording() else (c.error or "en attente")
                            for c in self.cameras}})
            for camera in self.cameras:  # HA forgets these states when it restarts
                if camera.detect:
                    await camera.publish_motion()
        except Exception as err:
            log.warning("Capteur non publié : %s", err or type(err).__name__)

    async def housekeeping(self):
        while True:
            try:
                self.cleanup()
                await self.publish()
            except Exception:
                log.exception("Ménage en échec")
            await asyncio.sleep(60)

    # ----- web page -----

    def event_or_404(self, request):
        meta = self.load(request.match_info["id"])
        if meta is None:
            raise web.HTTPNotFound(text="Clip introuvable : il a été effacé.")
        return meta

    async def api_state(self, _):
        events = [{**m, "photo": (EVENTS / m["id"] / "photo.jpg").exists(),
                   "ready_at": m["time"] + self.after + STREAM_LAG_S} for m in self.all_events()]
        return web.json_response({
            "events": events, "ring_minutes": self.ring_s // 60, "keep_days": self.keep_s // 86400,
            "cameras": [{"slug": c.slug, "name": c.name, "recording": c.is_recording(), "error": c.error}
                        for c in self.cameras]})

    async def api_flag(self, request):
        meta = self.event_or_404(request)
        changes = {"vu": {"seen": True}, "rejeter": {"rejected": time.time(), "seen": True},
                   "restaurer": {"rejected": None}}.get(request.match_info["action"])
        if changes is None:
            raise web.HTTPNotFound()
        self.update(meta["id"], **changes)
        self.spawn(self.publish())
        return web.json_response({"ok": True})

    async def api_photo(self, request):
        path = EVENTS / self.event_or_404(request)["id"] / "photo.jpg"
        if not path.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})

    async def temp_clip(self, key, slug, start, end):
        """Short-lived MP4, rebuilt at most every 30 s so that seeking hits one stable file."""
        dest = TMP / f"{key}-{int(time.time() // 30)}.mp4"
        async with self.lock:
            if not dest.exists():
                try:
                    await build_mp4(pick_segments(segments(slug), start, end), dest)
                except Exception as err:
                    raise web.HTTPServiceUnavailable(text=str(err))
        return dest.stem

    async def api_prepare(self, request):
        """Name of the file to play: the finished clip, or what is recorded so far."""
        ident = request.match_info["id"]
        camera = next((c for c in self.cameras if c.slug == ident), None)
        if camera:
            now = time.time()
            stem = await self.temp_clip(f"direct-{camera.slug}", camera.slug, now - self.ring_s, now)
            return web.json_response({"url": f"tmp/{stem}.mp4"})
        meta = self.event_or_404(request)
        if (EVENTS / meta["id"] / "clip.mp4").exists():
            return web.json_response({"url": f"clip/{meta['id']}.mp4"})
        stem = await self.temp_clip(f"encours-{meta['id']}", meta["camera"], *self.window(meta))
        return web.json_response({"url": f"tmp/{stem}.mp4"})

    async def get_clip(self, request):
        path = EVENTS / self.event_or_404(request)["id"] / "clip.mp4"
        if not path.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def get_tmp(self, request):
        path = TMP / f"{request.match_info['name']}.mp4"
        if not path.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def index(self, _):
        return web.FileResponse(Path(__file__).with_name("index.html"), headers={"Cache-Control": "no-cache"})

    def app(self):
        @web.middleware
        async def only_ingress(request, handler):
            if request.remote != ALLOWED_IP:
                raise web.HTTPForbidden()
            return await handler(request)

        app = web.Application(middlewares=[only_ingress])
        app.router.add_get("/", self.index)
        app.router.add_get("/api/state", self.api_state)
        app.router.add_get("/api/prepare/{id:[a-z0-9_-]+}", self.api_prepare)
        app.router.add_post("/api/{action:[a-z]+}/{id:[a-z0-9-]+}", self.api_flag)
        app.router.add_get("/photo/{id:[a-z0-9-]+}.jpg", self.api_photo)
        app.router.add_get("/clip/{id:[a-z0-9-]+}.mp4", self.get_clip)
        app.router.add_get("/tmp/{name:[a-z0-9_-]+}.mp4", self.get_tmp)
        return app

    async def main(self):
        for folder in (RING, EVENTS, TMP):
            folder.mkdir(parents=True, exist_ok=True)
        async with aiohttp.ClientSession() as session:
            self.ha = HomeAssistant(session, self.on_event)
            self.cameras = [Camera(c, self.ha) for c in self.opt.get("cameras", [])]
            if not self.cameras:
                log.warning("Aucune caméra dans les options de l'app")
            runner = web.AppRunner(self.app(), access_log=None)
            await runner.setup()
            await web.TCPSite(runner, "0.0.0.0", PORT).start()
            for meta in self.all_events():  # clips interrupted by a restart
                if meta["state"] == "recording":
                    self.spawn(self.finish(meta["id"]))
            try:
                async with asyncio.TaskGroup() as group:
                    group.create_task(self.ha.run())
                    group.create_task(self.housekeeping())
                    for camera in self.cameras:
                        group.create_task(camera.run())
            finally:
                await runner.cleanup()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(Recorder(json.loads(OPTIONS.read_text(encoding="utf-8"))).main())
