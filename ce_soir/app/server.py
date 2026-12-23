"""What to watch tonight, among our subscriptions. One page inside Home Assistant."""
import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

import aiohttp
from aiohttp import web

from picker import card, pick
from tmdb import PLATFORMS, Tmdb, TmdbError
from tv import Tv, TvError

log = logging.getLogger("ce_soir")

DATA = Path(os.environ.get("DATA_DIR", "/data"))
PORT = int(os.environ.get("PORT", 8099))
ALLOWED_IP = os.environ.get("ALLOWED_IP", "172.30.32.2")  # HA ingress
HERE = Path(__file__).parent
KEY = re.compile(r"(movie|tv):(\d{1,9})")
VERDICTS = ("like", "seen", "no", "later")
AGAIN_S = 3 * 86400


class App:
    def __init__(self, options):
        self.tmdb = Tmdb(options.get("tmdb_key"), {name: options.get(name, True) for name in PLATFORMS})
        self.tv = Tv(options.get("tv_remote"))
        self.file = DATA / "avis.json"
        saved = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}
        self.opinions, self.shown = saved.get("opinions", {}), saved.get("shown", {})

    def save(self):
        self.shown = {k: t for k, t in self.shown.items() if time.time() - t < AGAIN_S}
        partial = self.file.with_suffix(".partial")
        partial.write_text(json.dumps({"opinions": self.opinions, "shown": self.shown}, ensure_ascii=False), encoding="utf-8")
        partial.replace(self.file)

    async def index(self, request):
        return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})

    async def api_picks(self, request):
        q = request.query
        kind = "tv" if q.get("kind") == "tv" else "movie"
        self.save()
        found = await pick(self.tmdb, kind, q.get("family") == "1", q.get("short") == "1", self.opinions, self.shown)
        self.shown.update({c["key"]: time.time() for c in found})
        self.save()
        return web.json_response(found)

    async def api_list(self, request):
        """Titles kept for later with where they are now, and the other opinions."""
        verdict = request.query["verdict"]
        if verdict not in VERDICTS:
            raise ValueError
        rows = sorted(((k, o) for k, o in self.opinions.items() if o["verdict"] == verdict), key=lambda r: -r[1]["at"])
        if verdict != "later":
            return web.json_response([{"key": k, "title": o["title"], "year": o["year"], "poster": o["poster"]} for k, o in rows])

        async def now(key):
            kind, number = key.split(":")
            return card(kind, await self.tmdb.details(kind, number), await self.tmdb.providers(kind))
        return web.json_response(await asyncio.gather(*(now(k) for k, _ in rows[:60])))

    async def api_search(self, request):
        text = request.query["q"].strip()[:100]
        rows = (await self.tmdb.get("/search/multi", query=text, language="fr-FR", include_adult="false"))["results"] if len(text) > 1 else []
        return web.json_response([
            {"key": f"{r['media_type']}:{r['id']}", "title": r.get("title") or r.get("name"), "poster": r.get("poster_path") or "",
             "year": (r.get("release_date") or r.get("first_air_date") or "")[:4], "kind": r["media_type"],
             "verdict": self.opinions.get(f"{r['media_type']}:{r['id']}", {}).get("verdict")}
            for r in rows if r["media_type"] in ("movie", "tv")][:10])

    async def api_opinion(self, request):
        body = await request.json()
        kind, number = KEY.fullmatch(body["key"]).groups()
        verdict = body["verdict"]
        if verdict is None:
            self.opinions.pop(body["key"], None)
        elif verdict in VERDICTS:
            d = await self.tmdb.details(kind, number)
            self.opinions[body["key"]] = {
                "verdict": verdict, "at": time.time(), "title": d.get("title") or d.get("name") or "", "poster": d.get("poster_path") or "",
                "year": (d.get("release_date") or d.get("first_air_date") or "")[:4], "genres": [g["id"] for g in d.get("genres", [])]}
        else:
            raise ValueError
        self.save()
        return web.json_response({"liked": sum(o["verdict"] == "like" for o in self.opinions.values())})

    async def api_state(self, request):
        return web.json_response({"key": bool(self.tmdb.key), "tv": bool(self.tv.entity), "liked": sum(o["verdict"] == "like" for o in self.opinions.values())})

    async def api_open(self, request):
        await self.tv.open((await request.json())["platform"])
        return web.json_response({})

    @web.middleware
    async def guard(self, request, handler):
        if ALLOWED_IP and request.remote != ALLOWED_IP:
            raise web.HTTPForbidden()
        # A page of another site cannot add this header without permission.
        if request.method not in ("GET", "HEAD") and request.headers.get("X-Ce-Soir") != "1":
            raise web.HTTPForbidden()
        try:
            return await handler(request)
        except (TmdbError, TvError) as error:
            return web.json_response({"error": str(error)}, status=502)
        except (AttributeError, KeyError, TypeError, ValueError):
            log.exception("Demande invalide")
            raise web.HTTPBadRequest(text="Demande invalide.")

    def pages(self):
        app = web.Application(middlewares=[self.guard])
        app.add_routes([
            web.get("/", self.index), web.get("/api/state", self.api_state), web.get("/api/picks", self.api_picks),
            web.get("/api/list", self.api_list), web.get("/api/search", self.api_search), web.post("/api/opinion", self.api_opinion), web.post("/api/open", self.api_open)])
        return app

    async def run(self):
        async with aiohttp.ClientSession() as self.tmdb.session, aiohttp.ClientSession() as self.tv.session:
            runner = web.AppRunner(self.pages(), access_log=None)
            await runner.setup()
            await web.TCPSite(runner, port=PORT).start()
            log.info("Prêt, clé TMDB %s", "enregistrée" if self.tmdb.key else "à saisir dans la configuration")
            await asyncio.Event().wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d/%m %H:%M:%S")
    asyncio.run(App(json.loads((DATA / "options.json").read_text(encoding="utf-8"))).run())
