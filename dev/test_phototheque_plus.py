"""Voice, quiz, people growing up, map, favorites, similar photos and films, on a small invented library.

    python dev/test_phototheque_plus.py <work dir> <agent.py> <python of the agent>
"""
import asyncio
import hashlib
import io
import json
import os
import random
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

work, agent, agent_python = map(Path, sys.argv[1:4])
for name in ("share", "data"):
    (work / name).mkdir(parents=True)
os.environ.update(ROOT_DIR=str(work / "share"), DATA_DIR=str(work / "data"), ALLOWED_IP="127.0.0.1")
sys.path.insert(0, str(Path(__file__).parent.parent / "phototheque" / "app"))
import aiohttp
from aiohttp import web
from PIL import Image

import cards
import quiz
import server

TOKEN, PAGE, LAN = "t" * 40, "http://127.0.0.1:18097", "http://127.0.0.1:18096"
HEAD, PC = {"X-Phototheque": "1"}, {"Authorization": "Bearer " + "t" * 40}
failures = 0
h = lambda n: hashlib.sha1(str(n).encode()).hexdigest()


def check(label, ok, detail=""):
    global failures
    failures += not ok
    print("OK   " if ok else "ECHEC", label, "" if ok else detail, flush=True)


def library(file):
    with closing(sqlite3.connect(file)) as db, db:
        db.executescript(
            "CREATE TABLE photos(sha1 TEXT, path TEXT, bytes INTEGER, taken_at TEXT, sure INTEGER, album TEXT, place TEXT, burst INTEGER, best INTEGER, dark INTEGER);"
            "CREATE TABLE people(id INTEGER, name TEXT, face TEXT, ref TEXT); CREATE TABLE presence(person INTEGER, sha1 TEXT); CREATE TABLE junk(sha1 TEXT, kind TEXT);"
            "CREATE TABLE to_check(person INTEGER, sha1 TEXT); CREATE TABLE last_edit(id INTEGER, label TEXT); CREATE TABLE bin(sha1 TEXT, taken_at TEXT, path TEXT); CREATE TABLE spots(sha1 TEXT, lat REAL, lon REAL); CREATE TABLE music(path TEXT, title TEXT);"
            "CREATE TABLE growing(person INTEGER, born TEXT, year INTEGER, sha1 TEXT, taken_at TEXT, x REAL, y REAL, size REAL)")
        names, places = ["Zelie", "Hugo", "Zoé", "Tom"], ["Lyon (Rhône)", "Brest (Finistère)", "Nice (Alpes-Maritimes)", "Lille (Nord)", "Pau (Pyrénées-Atlantiques)"]
        for i, n in enumerate(names, 1):
            db.execute("INSERT INTO people VALUES(?,?,NULL,?)", (i, n, f"f{i}"))
        for n in range(160):
            year = 2018 + n % 8
            db.execute("INSERT INTO photos VALUES(?,?,1000,?,1,'A',?,?,?,0)", (h(n), f"A/{n}.jpg", f"{year}-0{1 + n % 9}-1{n % 9} 10:00:00", places[n % 5], 1 if n in (150, 151) else None, int(n == 150)))
            db.execute("INSERT INTO presence VALUES(?,?)", (1 + n % 4, h(n)))
            if n < 30:
                db.execute("INSERT INTO spots VALUES(?,?,?)", (h(n), 45 + n / 100, 4.8))
        db.execute("INSERT INTO junk VALUES(?, 'capture')", (h(9),))
        db.executescript("CREATE TABLE added(sha1 TEXT, at TEXT); CREATE TABLE added_days(day TEXT, total INTEGER, unseen INTEGER)")
        today, before = (time.strftime("%Y-%m-%d", time.localtime(time.time() - d * 86400)) for d in (0, 3))
        db.executemany("INSERT INTO added VALUES(?,?)", [(h(n), f"{today} 0{9 - n}:00") for n in range(3)] + [(h("absente"), f"{today} 01:00")] + [(h(n), f"{before} 10:00") for n in range(20, 40)])
        db.executemany("INSERT INTO added_days VALUES(?,?,?)", [(today, 5, 1), (before, 900, 0)])
        db.execute("INSERT INTO music VALUES('a/b.mp3','Chanson')")
        for i, born in ((1, "2014-03-05"), (2, None)):
            for year in range(2018, 2026):
                sha1 = next(h(n) for n in range(160) if 2018 + n % 8 == year and 1 + n % 4 == i) if any(2018 + n % 8 == year and 1 + n % 4 == i for n in range(160)) else h(year - 2018)
                db.execute("INSERT INTO growing VALUES(?,?,?,?,?,.5,.4,.2)", (i, born, year, sha1, f"{year}-07-01 10:00:00"))


async def main():
    app = server.App({"pc_token": TOKEN, "drop_folder": "Nouvelles photos", "lan_url": LAN}, None)
    root = work / "share"
    library(root / "snapshot.db")
    for n in range(160):
        file = root / "view" / h(n)[:2] / f"{h(n)}.jpg"
        file.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480) if n % 2 else (480, 640), (n, 90, 200 - n)).save(file)

    print("--- Quiz")
    file = root / "snapshot.db"
    good, varied, kinds = True, True, set()
    with closing(sqlite3.connect(file)) as db:
        taken = dict(db.execute("SELECT sha1, substr(taken_at, 1, 10) FROM photos"))
    for seed in range(60):
        l = quiz.questions(file, 10, {h(3)}, random.Random(seed))
        good &= len(l) == 10 and len({q["sha1"] for q in l}) == 10
        days = [taken[q["sha1"]] for q in l]
        varied &= len(set(days)) == len(days)
        for q in l:
            kinds.add(q["text"].split()[0] + q["text"].split()[1])
            good &= len(q["options"]) == len(set(q["options"])) == 4 and 0 <= q["answer"] < 4 and q["sha1"] not in (h(3), h(9), h(151))
            n = next(n for n in range(160) if h(n) == q["sha1"])
            right = q["options"][q["answer"]]
            if q["text"].startswith("En quelle"):
                good &= right == str(2018 + n % 8)
            if q["text"].startswith("Quel âge"):
                good &= right == f"{int(q['more'][-4:]) - 2014} ans"
    check("questions : quatre réponses différentes, la bonne est juste", good)
    check("questions : jamais deux fois le même jour", varied)
    check("questions : les quatre sortes", len(kinds) == 4, kinds)
    check("âges", [quiz.age_text("2014-03-05", d) for d in ("2014-03-06", "2014-07-05", "2016-03-04", "2016-03-05")] == ["naissance", "4 mois", "23 mois", "2 ans"])

    print("--- Cadre photo")
    import frame
    try:
        frame.choose(file, "2018-01")
        check("sans notes du PC : refusé", False)
    except frame.FrameError as error:
        check("sans notes du PC : refusé", "allume-le" in str(error))
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("CREATE TABLE frame(sha1 TEXT PRIMARY KEY, score REAL)")
        for n in range(200, 270):  # 60 the same day, 10 on other days
            day = 5 if n < 260 else n - 250
            db.execute("INSERT INTO photos VALUES(?,?,1000,?,1,'A',NULL,NULL,1,0)", (h(n), f"A/{n}.jpg", f"2026-11-{day:02} 10:00:{n % 60:02}"))
            if n != 269:  # looks private: the PC gave it no mark
                db.execute("INSERT INTO frame VALUES(?,?)", (h(n), 0.4 if n >= 260 else 0.8 if n == 200 else 0.5))
    chosen = frame.choose(file, "2026-11", {h(259)}, {h(261)})
    check("30 photos, dans l'ordre du mois", len(chosen) == len(set(chosen)) == 30 and chosen.index(h(200)) < chosen.index(h(260)), len(chosen))
    check("les autres jours ont leur place", {h(n) for n in (260, *range(262, 269))} <= set(chosen))
    check("favori pris, photo jetée ou intime jamais", h(259) in chosen and not {h(261), h(269)} & set(chosen))
    check("mois sans photo, mois invalide", frame.choose(file, "2025-01") == [])
    for n in range(200, 270):
        if n != 262:  # the picture never came
            picture = root / "view" / h(n)[:2] / f"{h(n)}.jpg"
            picture.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1920, 1080), (n % 250, 90, 100)).save(picture, exif=b"Exif\0\0MM\0*\0\0\0\x08\0\0\0\0\0\0")
    with Image.open(io.BytesIO(frame.reduced(root / "view", h(200)))) as image:
        check("copies réduites, sans détail de l'original", image.size == (1280, 720) and not image.getexif() and "exif" not in image.info)
    check("photo jamais arrivée sur le Pi : passée", frame.reduced(root / "view", h(262)) is None)
    from datetime import datetime
    check("mois d'avant", [frame.before(datetime(2027, m, 5)) for m in (1, 2, 12)] == ["2026-12", "2027-01", "2027-11"])

    print("--- Images pour la TV")
    face = cards.crop(root / "view" / h(1)[:2] / f"{h(1)}.jpg", .02, .98, .4)
    for name, data in {"titre": cards.title("Quiz photo", "Dix questions"), "année": cards.year(face, 2018, "2 ans"),
                       "question": cards.question(face, 1, 10, "Quel âge a Anne-Sophie ici ?", ["Châteauneuf-de-Galaure (Drôme)", "b", "c", "d"], 1, "12 août 2018")}.items():
        with Image.open(io.BytesIO(data)) as image:
            check(f"image « {name} »", image.size == (1920, 1080))
        (work / f"{name}.jpg").write_bytes(data)

    async with aiohttp.ClientSession() as http:
        app.session = http
        for part, port in ((app.pages(), 18097), (app.lan(), 18096)):
            runner = web.AppRunner(part, access_log=None)
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", port).start()

        async def get(url, **more):
            async with http.get(url, **more) as r:
                data = await r.read()
                return r.status, json.loads(data) if "json" in r.content_type else data

        async def post(path, body, headers=HEAD):
            async with http.post(PAGE + path, json=body, headers=headers) as r:
                return r.status, (await r.json() if "json" in r.content_type else await r.text())

        print("--- Pages")
        status, lib = await get(PAGE + "/api/library")
        check("carte, musiques et portraits envoyés au téléphone", len(lib["spots"]) == 30 and lib["music"] == [["a/b.mp3", "Chanson"]] and len(lib["growing"]) == 2 and lib["growing"][0]["years"][0][2] == "4 ans", lib["growing"])
        import re
        wanted = re.findall(r'(?:src|href)="([\w.]+\.(?:js|css))"', (await get(PAGE + "/"))[1].decode())
        check("tous les fichiers de la page sont connus", len(wanted) >= 11, wanted)
        for page in (*wanted, "leaflet.js", "leaflet.css"):
            check(f"{page} servi", (await get(f"{PAGE}/{page}"))[0] == 200)
        status, data = await get(f"{PAGE}/portrait/1/2020")
        check("portrait servi", status == 200 and data[:2] == b"\xff\xd8", status)
        check("portrait inconnu", (await get(f"{PAGE}/portrait/1/1990"))[0] == 404)
        status, l = await get(PAGE + "/api/quiz")
        check("quiz servi", status == 200 and len(l) == 10)

        print("--- Tri à la suite")
        import edits
        for kind, n in (("throw", 1), ("keep", 2), ("throw", 3), ("keep", 4), ("restore", 1), ("throw", 5), ("throw", 1)):
            status, answer = await post("/api/edits", {"kind": kind, "photos": [h(n)]})
        got = [(e["kind"], [next(n for n in range(9) if h(n) == s) for s in e["photos"]]) for e in answer["edits"]]
        check("réponses réunies sans changer l'ordre", got == [("throw", [1, 3, 5]), ("keep", [2, 4]), ("restore", [1]), ("throw", [1])], got)
        check("le PC attend la fin du tri", app.edits.take() == [])
        app.edits.touched -= edits.PAUSE_S
        taken = app.edits.take()
        check("puis reçoit tout", len(taken) == 4 and len(app.edits.take()) == 4)
        await post("/api/edits", {"kind": "keep", "photos": [h(6)]})
        check("réponse déjà partie jamais complétée", len(app.edits.list()) == 5)
        app.edits.done([(e["id"], None) for e in taken])
        app.edits.touched, before = 0, app.edits.touched
        app.edits.done([(e["id"], None) for e in app.edits.take()])
        await post("/api/edits", {"kind": "keep", "photos": [h(6)]})
        app.edits.db.execute("UPDATE edits SET at=at-?", (edits.LONGEST_S,))
        app.edits.db.commit()
        check("un long tri n'attend pas indéfiniment", len(app.edits.take()) == 1)
        app.edits.done([(app.edits.list()[0]["id"], None)])
        check("derniers ajouts : dans l'ordre, sans photo inconnue", [lib["photos"][i][0] for i, _ in lib["added"][:4]] == [h(0), h(1), h(2), h(20)] and len(lib["added"]) == 23 and lib["added_days"][0][1:] == [5, 1], (lib["added"][:4], lib["added_days"]))
        check("bibliothèque demandée à plusieurs en même temps", len({len(l[1]["photos"]) for l in [app.changed()] and await asyncio.gather(*[get(PAGE + "/api/library") for _ in range(4)])}) == 1 and app.library)

        print("--- Corrections")
        for one in app.edits.list():
            app.edits.db.execute("DELETE FROM edits")
        app.edits.db.commit()
        for body in ({"what": "album", "photos": [h(1)], "out": True}, {"what": "album", "photos": [h(2)], "out": True}, {"what": "album", "photos": [h(1)], "out": False}, {"what": "date", "photos": [h(3)], "out": True},
                     {"what": "grow", "photos": [h(3)], "out": True, "ref": "f12"}):
            status, answer = await post("/api/edits", {"kind": "out", **body})
        check("sorties d'un groupe, réunies dans l'ordre", [(e["what"], e["out"], len(e["photos"])) for e in answer["edits"]] == [("album", True, 2), ("album", False, 1), ("date", True, 1), ("grow", True, 1)], answer)
        for n in (4, 5):
            status, answer = await post("/api/edits", {"kind": "move", "ref": "f12", "to": "p3", "photos": [h(n)], "out": True})
        check("rangées chez quelqu'un d'autre", status == 200 and len(answer["edits"]) == 5 and answer["edits"][-1]["photos"] == [h(4), h(5)], answer)
        check("« aucun groupe » accepté", (await post("/api/edits", {"kind": "out", "what": "none:person", "photos": [h(8)], "out": True}))[0] == 200)
        for n in (6, 7):
            status, answer = await post("/api/edits", {"kind": "put", "what": "album", "to": " Mer ", "photos": [h(n)]})
        check("rangées dans un autre album", status == 200 and answer["edits"][-1]["photos"] == [h(6), h(7)] and answer["edits"][-1]["to"] == "Mer", answer)
        wrong = [(await post("/api/edits", {"kind": "put", "what": "album", "to": "Mer", "photos": [h(1)], **b}))[0] for b in ({"to": " "}, {"to": 3}, {"what": "date"}, {"photos": []}, {"to": "x" * 501})]
        check("rangements mal formés refusés", wrong == [400] * 5, wrong)
        refused = [(await post("/api/edits", b))[0] for b in ({"kind": "out", "what": "photos", "photos": [h(1)], "out": True}, {"kind": "out", "what": "album", "photos": [], "out": True}, {"kind": "out", "what": "album", "photos": [h(1)], "out": 1},
            {"kind": "out", "what": "grow", "photos": [h(1)], "out": True}, {"kind": "move", "ref": "f12", "to": "Rose", "photos": [h(1)], "out": True}, {"kind": "move", "ref": "f12", "to": "p3", "photos": ["x"], "out": True})]
        check("demandes mal formées refusées", refused == [400] * 6, refused)
        app.edits.db.execute("DELETE FROM edits")
        app.edits.db.commit()

        print("--- Favoris")
        check("cœur ajouté deux fois, gardé une fois", (await post("/api/favorite", {"photo": h(1), "on": True}))[0] == 200 and (await post("/api/favorite", {"photo": h(1), "on": True}))[1]["favorites"] == [h(1)])
        await post("/api/favorite", {"photo": h(2), "on": True})
        check("cœur retiré", (await post("/api/favorite", {"photo": h(1), "on": False}))[1]["favorites"] == [h(2)])
        check("favori abîmé refusé", (await post("/api/favorite", {"photo": "x", "on": True}))[0] == 400)
        check("favori venu d'un autre site refusé", (await post("/api/favorite", {"photo": h(1), "on": True}, {}))[0] == 403)
        check("favoris dans l'état", (await get(PAGE + "/api/state"))[1]["favorites"] == [h(2)])

        print("--- Photos similaires")
        import numpy as np
        base = np.random.default_rng(1).normal(size=(160, 512)).astype(np.float32)
        base[5] = base[4] + .1 * base[5]
        base /= np.linalg.norm(base, axis=1, keepdims=True)
        rows = np.empty(160, np.dtype([("sha1", "V20"), ("v", "<f2", (512,))]))
        rows["v"] = base
        rows["sha1"] = [np.void(bytes.fromhex(h(n))) for n in range(160)]
        (root / "models").mkdir(exist_ok=True)
        rows.tofile(app.search.vectors)
        app.search.download = lambda *a: asyncio.sleep(0)
        os.environ["SEARCH_PYTHON"] = str(agent_python)
        for name in server.Search.__init__.__globals__["FILES"]:
            (root / "models" / name).write_bytes(b"x")  # finding similar photos must not open the model
        status, answer = await get(f"{PAGE}/api/similar/{h(4)}")
        check("la plus proche d'abord, sans elle-même", status == 200 and answer[0] == h(5) and h(4) not in answer and len(answer) == 60, answer if status != 200 else answer[:2])
        check("photo sans description : liste vide", (await get(f"{PAGE}/api/similar/{'0' * 40}"))[1] == [])
        await app.search.stop()

        print("--- Films")
        check("film demandé", (await post("/api/films", {"year": 2024, "music": "a/b.mp3"}))[1]["films_asked"][0]["year"] == 2024)
        todo = (await get(LAN + "/agent/todo", headers=PC))[1]
        check("le PC reçoit la demande et les favoris", todo["films"] == [{"year": 2024, "music": "a/b.mp3"}] and todo["favorites"] == [h(2)], todo)
        async with http.post(LAN + "/agent/film/2024/failed", json={"error": "raté"}, headers=PC) as r:
            check("échec noté, demande plus renvoyée", r.status == 200 and not (await get(LAN + "/agent/todo", headers=PC))[1]["films"] and app.films()["films_asked"][0]["error"] == "raté")
        film = b"\0\0\0 ftypisom" + bytes(range(256)) * 5000
        for data, headers, wanted in ((b"pas un film du tout", PC, 400), (film, {}, 401), (film, PC, 200)):
            async with http.put(LAN + "/agent/film/2024", data=data, headers=headers) as r:
                check(f"envoi du film : {wanted}", r.status == wanted, r.status)
        check("film prêt, demande close", [f["year"] for f in app.films()["films"]] == [2024] and not app.films()["films_asked"])
        check("film lu par morceaux", (await get(PAGE + "/film/2024", headers={"Range": "bytes=4-7"})) == (206, b"ftyp"))
        check("film sur la TV : clé exigée", (await get(f"{LAN}/tv/{app.tv_key}/film-2024.mp4", headers={"Range": "bytes=4-7"})) == (206, b"ftyp") and (await get(f"{LAN}/tv/x/film-2024.mp4"))[0] == 404)

        print("--- TV")
        shown, real_sleep, real_ha = [], asyncio.sleep, app.ha

        async def tv(method, path, body=None):
            if method == "POST" and path.endswith("play_media"):
                name = body["media_content_id"]
                shown.append((name.rsplit("/", 1)[1], (await get(name))[0]))
                return {}
            tv.polls += 1
            return {"state": "playing" if tv.polls % 3 else "idle", "attributes": {"app_id": server.CAST_APP}}
        tv.polls = 0
        app.ha = tv

        async def play(starting):
            shown.clear()
            asyncio.sleep = lambda s: real_sleep(0)
            try:
                answer = await starting
                await asyncio.wait_for(app.tv_task, 30)
            finally:
                asyncio.sleep = real_sleep
            return answer
        await play(app.start_quiz("media_player.x"))
        check("quiz : titre, 10 questions et réponses, fin", len(shown) == 22 and all(n.startswith("card-") and s == 200 for n, s in shown), shown)
        check("image de l'écran : clé exigée", (await get(f"{LAN}/tv/x/{shown[-1][0]}"))[0] == 404)
        check("« Zelie qui grandit »", await play(app.said("media_player.x", "Zelie qui grandit")) == "Voilà Zelie au fil des années." and len(shown) == 9, shown)
        check("« le film 2024 »", await play(app.said("media_player.x", "le film 2024")) == "Voilà le film 2024." and shown == [("film-2024.mp4", 200)], shown)
        check("« le film de 1999 »", "pas encore" in await app.said("media_player.x", "le film de 1999"))
        started = []

        async def start(player, photos, seconds, shuffle=False):
            started.append(photos)
        app.start_tv = start

        async def find(text):
            return {"photos": [h(n) for n in (9, 150, 151, *range(60, 120))], "text": "la plage"}
        app.search.find = find
        answer = await app.said("media_player.x", "Zelie à la plage")
        check("recherche dite : ni capture ni rafale, 40 au plus", answer == "Voilà 40 photos." and len(started[0]) == 40 and h(9) not in started[0] and h(150) in started[0] and h(151) not in started[0], answer)
        check("« nos photos préférées »", await app.said("media_player.x", "nos photos préférées") == "Voilà les photos préférées." and started[1] == [h(2)], started[1:])
        check("« les souvenirs du jour »", "souvenir" in await app.said("media_player.x", "les souvenirs du jour"))
        said = []
        app.publisher.reply = said.append
        await app.order(server.COMMAND, json.dumps({"player": "media_player.x", "text": "Zelie"}))
        await app.order(server.COMMAND, "abîmé")
        await app.order(server.COMMAND, json.dumps({"player": "../x", "text": "un quiz"}))
        check("réponse à dire publiée, demandes abîmées sans dégât", said == ["Voilà 40 photos.", "Je n'ai pas compris la demande.", "Écran inconnu."], said)

        print("--- Animaux et photos supprimées ailleurs")
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("CREATE TABLE pets(person INTEGER)")
            db.execute("INSERT INTO pets VALUES(4)")
            db.execute("INSERT INTO junk VALUES(?, 'deleted')", (h(12),))
        app.changed()
        lib = (await get(PAGE + "/api/library"))[1]
        check("animaux et suppressions envoyés au téléphone", lib["pets"] == [{"id": 4, "name": "Tom"}] and [lib["photos"][i][0] for i in lib["junk"]["deleted"]] == [h(12)], lib["pets"])
        new = {"kind": "pet", "remove": False, "ref": None, "name": " Félix ", "species": "chat", "breed": "", "colour": "roux", "since": 2019}
        status, r = await post("/api/edits", new)
        check("animal demandé", status == 200 and r["edits"][-1]["name"] == "Félix" and r["edits"][-1]["since"] == 2019, r)
        check("animal à retirer", (await post("/api/edits", {"kind": "pet", "remove": True, "ref": "p4", "name": "Tom"}))[0] == 200)
        bad = [{**new, "since": "2019"}, {**new, "remove": 1}, {**new, "name": ""}, {**new, "ref": "x"}, {"kind": "pet", "remove": True, "name": "Tom"}]
        check("demandes abîmées refusées", [(await post("/api/edits", b))[0] for b in bad] == [400] * 5)

        print("--- Album du cadre photo")
        from urllib.parse import parse_qs, urlsplit

        import album
        google = {"albums": {}, "items": 0, "calls": [], "down": False, "expired": False}

        async def token(request):
            form = await request.post()
            google["calls"].append(form["grant_type"])
            if form["grant_type"] == "refresh_token" and google["expired"]:
                return web.json_response({"error": "invalid_grant"}, status=400)
            good = form["grant_type"] == "refresh_token" or album.base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode() == google["challenge"]
            return web.json_response({"access_token": "a", "refresh_token": "r", "expires_in": 3600, "scope": album.SCOPES}) if good else web.json_response({"error": "invalid_grant"}, status=400)

        async def new_album(request):
            google["albums"]["al"] = []
            return web.json_response({"id": "al", "productUrl": "https://photos.google.com/lr/album/al"})

        async def upload(request):
            google["items"] += 1
            return web.Response(text=f"t{google['items']}")

        async def create(request):
            body = await request.json()
            if body["albumId"] not in google["albums"]:
                return web.json_response({"error": {"message": "no album"}}, status=404)
            tokens = [i["simpleMediaItem"]["uploadToken"] for i in body["newMediaItems"]]
            google["albums"]["al"] += ["m" + t for t in tokens]
            return web.json_response({"newMediaItemResults": [{"uploadToken": t, "mediaItem": {"id": "m" + t}} for t in tokens]})

        async def remove(request):
            ids = (await request.json())["mediaItemIds"]
            if google["down"]:
                return web.json_response({"error": {"message": "down"}}, status=500)
            if not set(ids) <= set(google["albums"]["al"]):
                return web.json_response({"error": {"message": "unknown"}}, status=400)
            google["albums"]["al"] = [i for i in google["albums"]["al"] if i not in ids]
            return web.json_response({})
        fake = web.Application()
        fake.add_routes([web.post("/token", token), web.post("/v1/albums", new_album), web.post("/v1/uploads", upload), web.post("/v1/mediaItems:batchCreate", create), web.post("/v1/albums/al:batchRemoveMediaItems", remove)])
        runner = web.AppRunner(fake, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 18095).start()
        check("sans identifiant Google : refusé", (await post("/api/frame/link", {}))[0] == 400 and not (await get(PAGE + "/api/frame"))[1]["configured"])
        app.album = album.Album(work / "data", "id", "secret", "http://127.0.0.1:18095", "http://127.0.0.1:18095/v1")
        asked = parse_qs(urlsplit((await post("/api/frame/link", {}))[1]["address"]).query)
        google["challenge"] = asked["code_challenge"][0]
        check("droits demandés : ajouter et modifier ses propres photos, rien d'autre", len(asked["scope"][0].split()) == 2 and "readonly" not in asked["scope"][0])
        check("réponse d'une autre demande refusée", (await post("/api/frame/link", {"address": "http://127.0.0.1:53682/?state=x&code=c"}))[0] == 400 and not app.album.linked)
        check("compte relié", (await post("/api/frame/link", {"address": f"http://127.0.0.1:53682/?state={asked['state'][0]}&code=c"}))[0] == 200 and app.album.linked)
        app.frame_due(datetime(2026, 12, 5))
        check("rien ne part avant le premier envoi à la main", app.frame_task is None)
        with closing(sqlite3.connect(file)) as db, db:
            for n in range(300, 330):
                db.execute("INSERT INTO photos VALUES(?,?,1000,?,1,'A',NULL,NULL,1,0)", (h(n), f"A/{n}.jpg", f"2026-12-{n % 28 + 1:02} 10:00:00"))
                db.execute("INSERT INTO frame VALUES(?,.5)", (h(n),))
                picture = root / "view" / h(n)[:2] / f"{h(n)}.jpg"
                picture.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (640, 480)).save(picture)
        shown = (await get(PAGE + "/api/frame?month=2026-11"))[1]["photos"]
        await post("/api/frame/off", {"sha1": shown[0], "off": True})
        check("photo écartée jamais proposée", shown[0] not in (await get(PAGE + "/api/frame?month=2026-11"))[1]["photos"])
        check("premier envoi", (await post("/api/frame/send", {"month": "2026-11"}))[0] == 200)
        await app.frame_task
        first = list(google["albums"]["al"])
        check("album rempli", len(first) in (29, 30) and app.album.saved["month"] == "2026-11", len(first))
        app.frame_due(datetime(2027, 1, 3))
        check("on attend le 4 du mois", app.frame_task.done())
        google["albums"]["al"].remove(first[3])  # deleted by hand in Google Photos
        google["down"] = True
        app.frame_due(datetime(2027, 1, 4))
        await app.frame_task
        check("retrait impossible : signalé, et rien n'est perdu", app.frame_error and app.news[-1]["kind"] == "probleme" and app.album.saved["month"] == "2026-11" and len(google["albums"]["al"]) > 30)
        sent, task = google["items"], app.frame_task
        app.frame_due(datetime(2027, 1, 4))
        check("pas d'essai en boucle", app.frame_task is task)
        google["down"], app.frame_tried = False, 0
        app.frame_due(datetime(2027, 1, 4))
        await app.frame_task
        now = google["albums"]["al"]
        check("mois suivant : les photos sont remplacées", len(now) == 15 and not set(now) & set(first) and app.album.saved["month"] == "2026-12", len(now))
        check("aucune photo envoyée deux fois", google["items"] == sent)
        app.frame_tried = 0
        app.frame_due(datetime(2027, 1, 20))
        check("une seule fois par mois", google["items"] == sent and app.frame_task.done())
        google["expired"], app.album.access = True, None
        await post("/api/frame/send", {"month": "2026-11"})
        await app.frame_task
        check("accord expiré : dit, et à relier", "expiré" in (app.frame_error or "") and not app.album.linked, app.frame_error)
        check("les secrets ne sortent pas de l'app", "secret" not in json.dumps((await get(PAGE + "/api/frame"))[1]))

        print("--- Copies de la base")
        import gzip
        with closing(sqlite3.connect(work / "base.db")) as db, db:
            db.execute("CREATE TABLE photos(id)")
            db.execute("INSERT INTO photos VALUES(1)")
        body = gzip.compress((work / "base.db").read_bytes())

        async def put(name, data, sha1=None, headers=PC):
            async with http.put(f"{LAN}/agent/backup/{name}", data=data, headers={**headers, "X-Sha1": sha1 or hashlib.sha1(data).hexdigest()}) as r:
                return r.status
        check("copie : jeton exigé", await put("photos-2026-12-01.db.gz", body, headers={}) == 401)
        import datetime
        days = [(datetime.date(2026, 11, 1) + datetime.timedelta(n)).isoformat() for n in range(54)]
        check("copies reçues", {await put(f"photos-{d}.db.gz", body) for d in days} == {200})
        kept = [k["name"][7:17] for k in (await get(LAN + "/agent/backup", headers=PC))[1]["kept"]]
        check("7 dernières et une par semaine gardées", kept == [*reversed(days[-7:]), "2026-12-13", "2026-12-06"], kept)
        broken = [await put("photos-2026-12-25.db.gz", body, "0" * 40), await put("photos-2026-12-25.db.gz", body[:-20]), await put("photos-2026-12-25.db.gz", gzip.compress(b"x" * 5000)), await put("..%2Fsnapshot.db", body)]
        check("copie abîmée refusée, les autres restent", broken == [400, 400, 400, 404] and len((await get(LAN + "/agent/backup", headers=PC))[1]["kept"]) == 9 and len(list((root / "backup").iterdir())) == 9, broken)
        check("copie relue", (await get(f"{LAN}/agent/backup/photos-{days[-1]}.db.gz", headers=PC))[1] == body)

    print("échecs :", failures)
    sys.exit(bool(failures))


asyncio.run(main())
