"""End-to-end test of "Ce soir" against a fake TMDB: python dev/test_ce_soir.py [--serve]   (--serve keeps it open in a browser)"""
import asyncio
import json
import logging
import io
import os
import sys
import tempfile
import time
from pathlib import Path

work = Path(tempfile.mkdtemp())
os.environ |= {"DATA_DIR": str(work), "ALLOWED_IP": "", "TMDB_API": "http://127.0.0.1:8198/3", "PORT": "8197", "API_URL": "http://127.0.0.1:8198/ha", "SUPERVISOR_TOKEN": "jeton-ha"}
sys.path.insert(0, str(Path(__file__).parent.parent / "ce_soir" / "app"))
import aiohttp
from aiohttp import web

import picker
import server
import tmdb

KEY = "a" * 32
failures, asked = 0, []
NAMES = [(8, "Netflix"), (1796, "Netflix Standard with Ads"), (119, "Amazon Prime Video"), (337, "Disney Plus"), (1899, "HBO Max"),
         (10, "Amazon Video"), (381, "Canal+"), (99, "Maxdome")]


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(("OK    " if ok else "ECHEC ") + name, "" if ok else detail, flush=True)


def title(kind, n):
    """Every 7th is only for rent, every 5th unrated, every 3rd for adults, every 4th long."""
    where = {"rent": [{"provider_id": 8}]} if n % 7 == 0 and n not in arrived else {"flatrate": [{"provider_id": [8, 119, 337, 1899, 381][n % 5]}, {"provider_id": 381}]}
    fr = "" if n % 5 == 0 else "16" if n % 3 == 0 else "U"
    d = {"id": n, "overview": f"Résumé {n} <b>brut</b>", "vote_average": 6 + n % 4, "vote_count": 500, "poster_path": None,
         "genres": [{"id": [28, 35, 18, 16][n % 4], "name": ["Action", "Comédie", "Drame", "Animation"][n % 4]}], "watch/providers": {"results": {"FR": where}}}
    long = n % 4 == 0
    if kind == "movie":
        return d | {"title": f"Film {n}", "release_date": "2020-01-01", "runtime": 150 if long else 90,
                    "release_dates": {"results": [{"iso_3166_1": "FR", "release_dates": [{"certification": ""}, {"certification": fr}]}]}}
    return d | {"name": f"Série {n}", "first_air_date": "2021-01-01", "number_of_seasons": 2, "episode_run_time": [] if n % 2 else [60 if long else 25],
                "last_episode_to_air": {"runtime": 25}, "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-MA" if fr == "16" else fr and "TV-PG"}]}}


tv, orders, events, ha, arrived = {"state": "off"}, [], [], {"status": 200}, set()


async def fake_ha(request):
    if request.headers.get("Authorization") != "Bearer jeton-ha":
        return web.json_response({}, status=401)
    if request.method == "GET":
        return web.json_response(tv)
    if "/events/" in request.path:
        events.append((request.path.split("/")[-1], await request.json()))
        return web.json_response({}, status=ha["status"])
    orders.append(await request.json())
    if tv["state"] == "off":
        tv["state"] = "on"
    return web.json_response([])


async def fake(request):
    path, q = request.path.removeprefix("/3"), request.query
    asked.append((path, dict(q)))
    if q.get("api_key") != KEY and request.headers.get("Authorization") != "Bearer eyJjeton":
        return web.json_response({}, status=401)
    parts = path.strip("/").split("/")
    if parts[0] == "watch":
        return web.json_response({"results": [{"provider_id": i, "provider_name": n} for i, n in NAMES]})
    if parts[0] == "discover" or parts[-1] == "recommendations":
        page = int(q.get("page", 1))
        ids = range(page * 20 - 19, page * 20 + 1) if parts[0] == "discover" else range(901, 911)
        return web.json_response({"total_pages": 6, "results": [
            {"id": n, "title": f"Titre {n}", "vote_average": 7, "vote_count": 500, "genre_ids": [title("movie", n)["genres"][0]["id"]]} for n in ids]})
    if parts[0] == "person":
        return web.json_response({"cast": [{"media_type": "movie", "id": 21, "vote_count": 9}, {"media_type": "movie", "id": 16, "vote_count": 8}, {"media_type": "movie", "id": 21, "vote_count": 9}],
                                  "crew": [{"media_type": "tv", "id": 18, "vote_count": 5, "job": "Director"}, {"media_type": "movie", "id": 22, "job": "Editor"}]})
    if q.get("query") == "acteur":
        return web.json_response({"results": [{"media_type": "person", "id": 5, "name": "X"}]})
    if parts[0] == "search":
        return web.json_response({"results": [{"media_type": "movie", "id": 11, "title": "Film 11"}, {"media_type": "person", "id": 1, "name": "X"}]})
    if parts[1] == "500":
        return web.json_response({}, status=500)
    return web.json_response(title(parts[0], int(parts[1])))


async def main():
    lines = io.StringIO()
    logging.basicConfig(stream=lines, level=logging.DEBUG)
    api = web.Application()
    api.router.add_route("*", "/ha/{all:.*}", fake_ha)
    api.router.add_get("/{all:.*}", fake)
    runner = web.AppRunner(api, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8198).start()
    app = server.App({"tmdb_key": KEY, "tv_remote": "remote.tv"})
    task = asyncio.create_task(app.run())
    await asyncio.sleep(.5)
    if "--serve" in sys.argv:
        print("http://127.0.0.1:8197", flush=True)
        await task
    head = {"X-Ce-Soir": "1"}
    async with aiohttp.ClientSession("http://127.0.0.1:8197") as web_:
        async def get(path):
            async with web_.get(path) as r:
                return r.status, await r.json()

        async def say(key, verdict, headers=head):
            async with web_.post("/api/opinion", json={"key": key, "verdict": verdict}, headers=headers) as r:
                return r.status
        found = await app.tmdb.providers("movie")
        check("quatre abonnements reconnus, ni location ni Canal+", found == {8: "Netflix", 1796: "Netflix", 119: "Prime Video", 337: "Disney+", 1899: "HBO Max"}, found)
        for kind in ("movie", "tv"):
            for family in (0, 1):
                for short in (0, 1):
                    app.shown = {}
                    status, rows = await get(f"/api/picks?kind={kind}&family={family}&short={short}")
                    numbers = [int(r["key"].split(":")[1]) for r in rows]
                    ok = status == 200 and len(set(numbers)) == 12 and all(r["on"] and n % 7 for r, n in zip(rows, numbers))
                    ok = ok and (not family or all(n % 3 and n % 5 for n in numbers)) and (not short or all(0 < r["minutes"] <= picker.SHORT[kind] for r in rows))
                    check(f"{kind} famille={family} court={short}", ok, rows)
        sent = [q for p, q in asked if p == "/discover/movie"][-1]
        check("abonnement seulement", sent["with_watch_monetization_types"] == "flatrate" and sent["watch_region"] == "FR" and sent["include_adult"] == "false", sent)
        app.shown = {}
        first, second = (await get("/api/picks"))[1], (await get("/api/picks"))[1]
        check("pas deux fois les mêmes", not {r["key"] for r in first} & {r["key"] for r in second}, (first, second))
        check("avis enregistrés", [await say("movie:11", "like"), await say("movie:12", "no"), await say("movie:13", "seen"), await say("movie:7", "later")] == [200] * 4)
        check("sans l'en-tête de la page : refusé", await say("movie:14", "like", {}) == 403)
        check("clé ou avis inventés : refusés", [await say("../x", "like"), await say("movie:1", "autre")] == [400, 400])
        said = app.opinions
        taste = picker.tastes(said, {})
        check("goûts : aimé positif, refusé négatif, un seul titre ne suffit pas à écarter un genre", 0 < taste[16] < .5 and -.2 < taste[28] < 0, taste)
        taste = picker.tastes(said, {"genres": {"28": 1, "37": -1}})
        check("le questionnaire l'emporte sur un titre", taste[28] > .5 and taste[37] == -1, taste)
        check("repartir de zéro : les anciens avis ne comptent plus", picker.tastes(said, {"since": 9e9}) == {}, "")
        app.shown = {}
        seen = [r for _ in range(6) for r in (await get("/api/picks"))[1]]
        check("un titre noté ne revient pas", not {r["key"] for r in seen} & set(app.opinions), "")
        check("dit pourquoi", any(r["why"] == "Film 11" for r in seen))
        later = (await get("/api/list?verdict=later"))[1]
        check("à voir : signale un titre sorti des abonnements", len(later) == 1 and later[0]["on"] == [], later)
        import watch
        check("contrôle : une fois par jour, à partir de 18 h", [watch.due(time.mktime(a), time.mktime(b)) for a, b in (
            ((2026, 1, 1, 18, 5, 0, 0, 0, -1), (2026, 1, 2, 17, 59, 0, 0, 0, -1)), ((2026, 1, 1, 18, 5, 0, 0, 0, -1), (2026, 1, 2, 18, 0, 0, 0, 0, -1)),
            ((2026, 1, 2, 18, 0, 0, 0, 0, -1), (2026, 1, 2, 23, 0, 0, 0, 0, -1)))] == [False, True, False])

        async def look(now):
            app.tmdb.cache.clear()
            return await watch.check(app.tmdb, app.opinions, lambda data: watch.send(web_ha, data), now)
        async with aiohttp.ClientSession() as web_ha:
            now = time.time()
            await say("movie:21", "later")
            await say("movie:16", "later")
            app.opinions["movie:28"] = app.opinions["movie:21"] | {"title": "Film 28"}
            del app.opinions["movie:28"]["on"]  # noted before this version
            check("rien de nouveau : silence", await look(now) == (4, 0) and not events, events)
            arrived.update({7, 28})
            ha["status"] = 500
            try:
                await look(now)
                lost = False
            except aiohttp.ClientError:
                lost = app.opinions["movie:7"]["on"] == [] and "told" not in app.opinions["movie:7"]
            check("annonce perdue : retentée plus tard", lost)
            ha["status"] = 200
            events.clear()
            check("deux titres arrivent : une seule annonce", await look(now) == (4, 2) and len(events) == 1 and events[0][0] == "ce_soir_disponible"
                  and events[0][1]["message"] == "Maintenant disponibles : « Film 7 » (Disney+), « Film 28 » (HBO Max).", events)
            check("pas annoncé deux fois", await look(now) == (4, 0) and len(events) == 1, events)
            rows = (await get("/api/list?verdict=later"))[1]
            check("la liste marque les nouveaux", {r["key"]: (r["new"], bool(r["on"])) for r in rows} == {"movie:7": (True, True), "movie:28": (True, True), "movie:21": (False, False), "movie:16": (False, True)}, rows)
            arrived.clear()
            await look(now)
            arrived.add(7)
            check("disparu puis revenu dans la semaine : pas de nouvelle annonce", await look(now + 5 * 86400) == (4, 0) and len(events) == 1)
            arrived.clear()
            await look(now)
            arrived.add(7)
            check("revenu des mois après : annoncé", await look(now + 90 * 86400) == (4, 1) and events[-1][1]["message"] == "« Film 7 » est maintenant sur Disney+.", events)
            app.opinions["movie:500"] = app.opinions["movie:21"] | {"title": "Perdu"}
            check("titre en panne : les autres sont contrôlés et montrés", (await look(now))[0] == 4 and {r["title"] for r in (await get("/api/list?verdict=later"))[1]} >= {"Perdu", "Film 21"})
            arrived.clear()
            app.tmdb.cache.clear()
            for key in ("movie:500", "movie:28", "movie:21", "movie:16"):
                del app.opinions[key]
        rows = (await get("/api/search?q=film"))[1]
        check("recherche : le titre, son abonnement, l'avis donné", [(r["key"], r["verdict"], r["on"]) for r in rows] == [("movie:11", "like", ["Prime Video"])], rows)
        rows = (await get("/api/search?q=acteur"))[1]
        check("recherche d'une personne : ses titres, abonnements d'abord, sans doublon", sorted(r["key"] for r in rows) == ["movie:16", "movie:21", "tv:18"] and [bool(r["on"]) for r in rows] == [True, True, False], rows)
        check("recherche vide", (await get("/api/search?q=")) == (200, []))
        app.shown = {}
        rows = (await get("/api/picks?genre=37"))[1]
        check("catégorie demandée à TMDB", [q for p, q in asked if p == "/discover/movie"][-1]["with_genres"] == "37" and len(rows) == 12, rows)
        async with web_.get("/api/picks?genre=999") as r:
            check("catégorie inventée : refusée", r.status == 400)

        async def profile(body, headers=head):
            async with web_.post("/api/profile", json=body, headers=headers) as r:
                return r.status
        check("questionnaire : réponses inventées ou autre site refusés", [await profile({"genres": {"1": 1}}), await profile({"genres": {"28": 5}}), await profile({"extras": {"x": 1}}), await profile({}, {})] == [400, 400, 400, 403])
        before = dict(app.opinions)
        check("questionnaire enregistré, rien d'effacé", await profile({"genres": {"28": -1, "35": 1}, "extras": {"asia": -1}, "forget": True}) == 200 and app.opinions == before)
        now = (await get("/api/state"))[1]
        check("état : goûts lisibles, anciennes réponses à part", now["opinions"] == 0 and now["unused"] == 4 and ["Comédie", 1] in now["tastes"] and ["Action", -1] in now["tastes"], now)
        app.shown = {}
        rows = [r for _ in range(3) for r in (await get("/api/picks"))[1]]
        check("genre refusé presque absent, genres inconnus glissés, titres notés absents", not any(28 in r["genre_ids"] for r in rows) and any(r["discover"] for r in rows) and not {r["key"] for r in rows} & set(before), [(r["key"], r["genre_ids"], r["discover"]) for r in rows])
        asked.clear()
        rows = (await get("/api/famous?page=2"))[1]
        genres = {q.get("with_genres") for p, q in asked if p.startswith("/discover")}
        check("titres connus : films et séries, sans le genre refusé", len({r["key"] for r in rows}) == len(rows) >= 20 and {r["kind"] for r in rows} == {"movie", "tv"} and "28" not in genres and "10759" not in genres and "35" in genres, (len(rows), genres))
        check("questionnaire gardé après un redémarrage", server.App({"tmdb_key": KEY}).profile == app.profile)
        check("on peut compter à nouveau les anciennes", await profile({"forget": False}) == 200 and (await get("/api/state"))[1]["opinions"] == 4 and app.profile["genres"]["35"] == 1)
        many = {n: [{"genre_ids": [35], "vote_average": 9 if n < 20 else 6}, [], 27 if n < 20 else 37 if n < 30 else 99] for n in range(10, 40)} | {n: [{"genre_ids": [35]}, [], None] for n in range(100, 130)}
        order = picker.ranked("movie", many, {}, {}, {}, None)
        check("découvertes de trois genres différents", {many[order[i]][2] for i in (3, 7, 11)} == {27, 37, 99} and not any(many[order[i]][2] for i in range(12) if i % 4 != 3), order[:12])
        ranks = lambda who: picker.ranked("movie", {1: [{"genre_ids": [35], "release_date": "1980-01-01", "original_language": "en"}, [], None], 2: [{"genre_ids": [35], "release_date": "2010-01-01", "original_language": "ja"}, [], None]}, {}, who, {}, None)
        check("vieux films et films d'Asie", all(ranks({"extras": {"old": -1}})[0] == 2 and ranks({"extras": {"asia": -1}})[0] == 1 for _ in range(20)))
        check("avis gardés après un redémarrage", server.App({"tmdb_key": KEY}).opinions == app.opinions)
        check("avis retiré", await say("movie:7", None) == 200 and "movie:7" not in app.opinions)
        rated = lambda fr, us: picker.for_family("tv", {"content_ratings": {"results": [{"iso_3166_1": "FR", "rating": fr}, {"iso_3166_1": "US", "rating": us}]}})
        check("non classé en France : avis américain", rated("NR", "TV-G") and not rated("NR", "NR") and not rated("16", "TV-G"))

        async def launch(platform, headers=head):
            async with web_.post("/api/open", json={"platform": platform}, headers=headers) as r:
                return r.status
        check("TV éteinte : allumée puis application", await launch("Netflix") == 200 and orders == [
            {"entity_id": "remote.tv"}, {"entity_id": "remote.tv", "activity": "https://www.netflix.com/title"}], orders)
        orders.clear()
        check("TV allumée : application seulement", [await launch(p) for p in ("Prime Video", "Disney+", "HBO Max")] == [200] * 3 and len(orders) == 3 and all("activity" in o for o in orders), orders)
        orders.clear()
        tv["state"] = "unavailable"
        check("TV absente, plateforme inconnue, autre site : rien n'est envoyé", [await launch("Netflix"), await launch("Autre"), await launch("Netflix", {})] == [502, 400, 403] and not orders, orders)
        app.tmdb.cache.clear()
        app.tmdb.key = "eyJjeton"
        check("jeton d'accès accepté, hors de l'adresse", (await get("/api/picks"))[0] == 200 and "api_key" not in asked[-1][1])
        app.tmdb.cache.clear()
        app.tmdb.key = "fausse"
        check("clé refusée", (await get("/api/picks")) == (502, {"error": "cle_refusee"}))
        app.tmdb.key = ""
        check("clé absente", (await get("/api/picks")) == (502, {"error": "cle"}) and (await get("/api/state"))[1]["key"] is False)
        app.tmdb.key = KEY
        check("panne de TMDB expliquée", await say("movie:500", "like") == 502)
        await runner.cleanup()
        app.tmdb.cache.clear()
        status, answer = await get("/api/picks")
        check("TMDB injoignable", status == 502 and "ne répond pas" in answer["error"] and KEY not in str(answer), answer)
        server.ALLOWED_IP = "10.0.0.1"
        async with web_.get("/") as r:
            check("autre adresse que Home Assistant : refusée", r.status == 403)
    check("la clé n'est jamais dans le journal", KEY not in lines.getvalue() and "eyJjeton" not in lines.getvalue(), "")
    task.cancel()
    print("échecs :", failures)
    sys.exit(bool(failures))

asyncio.run(main())
