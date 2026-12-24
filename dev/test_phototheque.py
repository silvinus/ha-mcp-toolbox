"""End-to-end test of the photo app, the NAS gate and the sorting agent, on throwaway folders.

    python dev/test_phototheque.py <work dir> <folder with sample photos> <agent.py> <python of the agent>
"""
import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

work, samples, agent, agent_python = map(Path, sys.argv[1:5])
for name in ("share", "data", "nas", "pc"):
    (work / name).mkdir(parents=True)
os.environ.update(ROOT_DIR=str(work / "share"), DATA_DIR=str(work / "data"), ALLOWED_IP="127.0.0.1")
sys.path.insert(0, str(Path(__file__).parent.parent / "phototheque" / "app"))
import aiohttp
from aiohttp import web

import nas as nas_module
import server

GIT = Path("C:/Program Files/Git/usr/bin")
os.environ["PATH"] = f"{GIT};{os.environ['PATH']}"
GATE = Path(__file__).parent.parent / "phototheque" / "nas" / "photos-gate"
NAS = work / "nas" / "Photos"
OFF = work / "nas" / "off"
TOKEN = "t" * 40
PAGE, LAN = "http://127.0.0.1:18099", "http://127.0.0.1:18098"
HEAD = {"X-Phototheque": "1"}
failures = 0


def check(label, ok, detail=""):
    global failures
    failures += not ok
    print("OK   " if ok else "ECHEC", label, "" if ok else detail, flush=True)


def unix(path):
    text = path.resolve().as_posix()
    return f"/{text[0].lower()}{text[2:]}"


async def main():
    import edits
    edits.PAUSE_S = 0  # the PC is called right after each answer here
    files = sorted(p for p in samples.rglob("*") if p.is_file())
    photos, video = [p for p in files if p.suffix.lower() == ".jpg"], next(p for p in files if p.suffix.lower() == ".mp4")
    OFF.mkdir(parents=True)
    power = lambda on: (OFF if on else NAS).rename(NAS if on else OFF)
    gate = [str(GIT / "perl.exe"), str(GATE), unix(NAS), str(NAS)]
    app = server.App({"pc_token": TOKEN, "drop_folder": "Nouvelles photos", "lan_url": LAN}, nas_module.Nas("", "", work / "data", gate))
    settings = work / "agent.json"
    settings.write_text(json.dumps({"url": LAN, "token": TOKEN, "root": str(work / "pc")}))
    env = {**os.environ, "PHOTOS_DB": str(work / "photos.db"), "PHOTOS_THUMBS": str(work / "thumbs"), "AGENT_SETTINGS": str(settings), "AGENT_JOURNAL": str(work / "journal.json")}

    async def sort():
        p = await asyncio.create_subprocess_exec(str(agent_python), "-X", "utf8", str(agent), "--once", env=env,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out = (await p.communicate())[0].decode(errors="replace")
        check("agent terminé sans erreur", p.returncode == 0, out[-1500:])

    async def nas_round(relist=False):
        if relist:
            app.listed = 0
        await app.nas_round()

    async with aiohttp.ClientSession() as http:
        app.session = http
        for part, port in ((app.pages(), 18099), (app.lan(), 18098)):
            runner = web.AppRunner(part, access_log=None)
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", port).start()

        async def post(path, body=None, raw=None, headers=HEAD):
            async with http.post(PAGE + path, json=body, data=raw, headers=headers) as r:
                return r.status, (await r.json() if "json" in r.content_type else await r.text())

        async def upload(file, name=None, album="", cut=False):
            data = file.read_bytes()
            status, start = await post("/api/upload", {"name": name or file.name, "size": len(data), "modified": 1700000000000, "album": album})
            if status != 200:
                return status, start
            offset = 0
            while offset < len(data):
                part = data[offset:offset + 300_000]
                if cut and offset:  # a phone that repeats a chunk it already sent
                    status, answer = await post(f"/api/upload/{start['id']}?offset=0", raw=part)
                    check("morceau répété refusé, reprise au bon endroit", status == 409 and answer["received"] == offset, answer)
                    cut = False
                offset = (await post(f"/api/upload/{start['id']}?offset={offset}", raw=part))[1]["received"]
            return await post(f"/api/upload/{start['id']}/finish", {})

        inbox = lambda: len(list((work / "share" / "inbox").iterdir()))
        counts = app.store.counts
        sha = lambda p: hashlib.sha1(p.read_bytes()).hexdigest()

        print("--- NAS éteint, PC éteint")
        await nas_round()
        status, a = await upload(photos[0], album="Été à la mer", cut=True)
        check("dépôt accepté", status == 200 and a.get("path") == f"Nouvelles photos/Été à la mer/{photos[0].name}", a)
        check("doublon reconnu", (await upload(photos[0], name="autre.jpg"))[1].get("already") == a["path"])
        check("type refusé", (await upload(photos[0], name="virus.exe"))[0] == 415)
        status, odd = await upload(photos[1], name="..\\../a:b?.jpg", album="../..")
        check("nom dangereux neutralisé", status == 200 and ".." not in odd["path"].split("/") and odd["path"].startswith("Nouvelles photos/"), odd)
        check("le Pi garde tout", inbox() == 2 and counts()["to_send"] == counts()["to_sort"] == 2, counts())

        print("--- PC allumé, NAS éteint")
        await sort()
        c = counts()
        check("trié mais toujours gardé (NAS pas servi)", c["to_sort"] == 0 and c["to_send"] == 2 and inbox() == 2, c)
        async with http.get(PAGE + "/api/library") as r:
            lib = await r.json()
        check("visible dans la visionneuse", len(lib["photos"]) == 2, lib["photos"])
        async with http.get(f"{PAGE}/view/{sha(photos[0])}") as r:
            check("grande image servie NAS éteint", r.status == 200 and (await r.read())[:2] == b"\xff\xd8")

        print("--- NAS allumé")
        power(True)
        await nas_round()
        copy = NAS / a["path"]
        check("copie identique sur le NAS", copy.exists() and copy.read_bytes() == photos[0].read_bytes())
        check("copies du Pi libérées", inbox() == 0 and counts()["to_send"] == 0 and counts()["on_nas"] if "on_nas" in counts() else inbox() == 0, counts())
        async with http.get(f"{PAGE}/api/original/{sha(photos[0])}", headers={"Range": "bytes=0-9"}) as r:
            check("original relu depuis le NAS", r.status == 206 and await r.read() == photos[0].read_bytes()[:10])

        print("--- NAS allumé, PC éteint")
        clash = NAS / "Nouvelles photos" / "Conflit" / "photo.jpg"
        clash.parent.mkdir()
        shutil.copy(photos[2], clash)
        status, b = await upload(photos[3], name="photo.jpg", album="Conflit")
        status, v = await upload(video, album="Conflit")
        await nas_round()
        await nas_round()
        check("nom déjà pris : l'ancienne photo est intacte", clash.read_bytes() == photos[2].read_bytes())
        renamed = [p for p in clash.parent.glob("photo (*).jpg")]
        check("nom déjà pris : la nouvelle est à côté", len(renamed) == 1 and renamed[0].read_bytes() == photos[3].read_bytes(), renamed)
        check("envoyées mais gardées (PC pas passé)", counts()["to_send"] == 0 and inbox() == 2, counts())

        print("--- Photos ajoutées directement sur le NAS, puis PC allumé")
        for p in photos[4:8]:
            (NAS / "Vacances").mkdir(exist_ok=True)
            shutil.copy(p, NAS / "Vacances" / p.name)
        (NAS / "Vacances" / "notes.txt").write_text("x")
        await nas_round(relist=True)
        check("nouveautés du NAS repérées", counts()["to_sort"] == 7, counts())
        await sort()
        c = counts()
        check("tout est trié et libéré", c["to_sort"] == c["to_send"] == 0 and inbox() == 0, c)
        async with http.get(PAGE + "/api/library") as r:
            lib, tag = await r.json(), r.headers["ETag"]
        check("9 éléments dont 1 vidéo", len(lib["photos"]) == 9 and sum(p[7] for p in lib["photos"]) == 1, len(lib["photos"]))
        async with http.get(PAGE + "/api/library", headers={"If-None-Match": tag}) as r:
            check("pas de renvoi inutile", r.status == 304)
        check("copie de sauvegarde sur le PC", (work / "pc" / "Vacances" / photos[4].name).read_bytes() == photos[4].read_bytes())

        print("--- Déplacement et disparition sur le NAS")
        import sqlite3
        ident = lambda: dict(sqlite3.connect(work / "photos.db").execute("SELECT path, id FROM photos"))
        old = ident()[f"Vacances/{photos[4].name}"]
        (NAS / "Corse").mkdir()
        (NAS / "Vacances" / photos[4].name).rename(NAS / "Corse" / "plage.jpg")
        (NAS / "Vacances" / photos[5].name).unlink()
        await nas_round(relist=True)
        await sort()
        check("photo déplacée : même fiche", ident().get("Corse/plage.jpg") == old, ident())
        async with http.get(PAGE + "/api/library") as r:
            paths = [p[8] for p in (await r.json())["photos"]]
        check("photo effacée du NAS : plus affichée", f"Vacances/{photos[5].name}" not in paths and "Corse/plage.jpg" in paths, paths)
        check("mais la copie du PC reste", (work / "pc" / "Vacances" / photos[5].name).exists())
        with app.store.db:
            app.store.db.executemany("INSERT INTO files(path,bytes,mtime,on_nas,sorted,added) VALUES(?,1,1,1,1,0)", [(f"x/{i}.jpg",) for i in range(100)])
        await nas_round(relist=True)
        check("disparition massive ignorée et signalée", app.nas_error and "disparu" in app.nas_error and not any(p.startswith("x/") for p in app.store.missing()), app.nas_error)

        print("--- Nommage et tri depuis le téléphone")
        from contextlib import closing
        shown = [p for p in ident() if p.startswith(("Corse/", "Vacances/", "Nouvelles photos/"))][:4]
        with closing(sqlite3.connect(work / "photos.db")) as pc, pc:
            pc.execute("DELETE FROM faces")
            pc.execute("DELETE FROM people")
            pc.executemany("INSERT INTO people(id, name, confirmed) VALUES(?,?,?)", [(1, "Zoé", 1), (2, None, 0), (3, None, 0)])
            for number, (path, who) in enumerate(zip(shown, (1, 2, 3, 3)), 1):
                pc.execute("INSERT INTO faces(id, photo_id, x1, y1, x2, y2, score, size, person_id, confirmed) SELECT ?, id, .2, .2, .6, .6, .9, 90, ?, ? FROM photos WHERE path=?",
                           (number, who, int(who == 1), path))
            pc.execute("UPDATE photos SET reason='empty' WHERE path=?", (shown[0],))
            sha1 = dict(pc.execute("SELECT path, sha1 FROM photos"))

        async def library():
            async with http.get(PAGE + "/api/library") as r:
                return await r.json()

        def pc_people():
            with closing(sqlite3.connect(work / "photos.db")) as pc:
                return dict(pc.execute("SELECT f.id, p.name FROM faces f LEFT JOIN people p ON p.id=f.person_id"))

        await sort()
        lib = await library()
        check("groupes sans nom proposés", [g["name"] for g in sorted(lib["people"], key=lambda g: g["ref"])] == ["Zoé", None, None], lib["people"])
        three = next(g["ref"] for g in lib["people"] if len(g["photos"]) == 2)
        check("photo sombre proposée", [lib["photos"][i][0] for i in lib["dark"]] == [sha1[shown[0]]], lib["dark"])
        for body in ({"kind": "name", "refs": ["1; DROP"], "name": "x"}, {"kind": "name", "refs": ["f1"], "name": "  "}, {"kind": "rm"},
                     {"kind": "answers", "ref": "f1", "answers": {"zz": True}}, {"kind": "answers", "ref": "f1", "answers": {"a" * 40: 1}}):
            check(f"demande invalide refusée ({body['kind']})", (await post("/api/edits", body))[0] == 400)
        check("réponse d'un autre site refusée", (await post("/api/edits", {"kind": "keep", "photos": ["a" * 40]}, headers={}))[0] == 403)
        await post("/api/edits", {"kind": "name", "refs": ["f1", "f2"], "name": "Zoé"})
        await post("/api/edits", {"kind": "name", "refs": [three], "name": " Tom  "})
        await post("/api/edits", {"kind": "answers", "ref": three, "answers": {sha1[shown[0]]: True}})
        status, answer = await post("/api/edits", {"kind": "answers", "ref": three, "answers": {sha1[shown[1]]: False}})
        check("réponses à la suite réunies", len(answer["edits"]) == 3 and len(answer["edits"][2]["answers"]) == 2, answer)
        await post("/api/edits", {"kind": "keep", "photos": [sha1[shown[0]]]})
        album = next(p[3] for p in lib["photos"] if p[3])
        await post("/api/edits", {"kind": "album", "album": album, "name": "Bel été"})
        await post("/api/edits", {"kind": "album", "album": "inconnu", "name": "Autre"})
        status, answer = await post("/api/edits", {"kind": "name", "refs": ["f999"], "name": "Personne"})
        status, answer = await post(f"/api/edits/{answer['edits'][-1]['id']}/cancel", {})
        check("réponse annulée avant l'envoi", answer["cancelled"] and len(answer["edits"]) == 6, answer)
        # The numbers of the unnamed groups change at each sorting: the answers must still reach the right faces.
        with closing(sqlite3.connect(work / "photos.db")) as pc, pc:
            pc.execute("UPDATE people SET id=5 WHERE id=3")
            pc.execute("UPDATE people SET id=3 WHERE id=2")
            pc.execute("UPDATE faces SET person_id=CASE person_id WHEN 3 THEN 5 WHEN 2 THEN 3 ELSE person_id END")
        lost = app.edits.take()  # the PC stops before reporting: the answers must come back
        check("réponse déjà partie : plus annulable", not (await post(f"/api/edits/{lost[0]['id']}/cancel", {}))[1]["cancelled"])
        await sort()
        check("noms appliqués aux bons visages", pc_people() == {1: "Zoé", 2: "Zoé", 3: "Tom", 4: "Tom"}, pc_people())
        lib = await library()
        tom = next(g for g in lib["people"] if g["name"] == "Tom")
        check("réponse « oui » visible dans l'app", sha1[shown[0]] in [lib["photos"][i][0] for i in tom["photos"]] and len(tom["photos"]) == 3, tom)
        check("photo gardée retirée du tri", lib["dark"] == [], lib["dark"])
        check("album renommé, dossier intact", "Bel été" in {p[3] for p in lib["photos"]} and set(ident()) >= set(shown))
        left = app.edits.list()
        check("seule la demande impossible est signalée", [(e["kind"], e["state"]) for e in left] == [("album", "refused")] and "inconnu" in left[0]["message"], left)
        check("message refermé", (await post(f"/api/edits/{left[0]['id']}/cancel", {}))[1]["edits"] == [])
        with app.store.db:  # the report was lost: same answers, already applied
            app.store.db.execute("INSERT INTO edits(id, kind, body, state, at) VALUES(?,?,?,'taken',0)", (lost[0]["id"], "name", json.dumps({"refs": ["f3"], "name": "Faux"})))
        await sort()
        check("jamais appliqué deux fois", pc_people()[3] == "Tom" and not app.edits.list(), pc_people())
        check("dernière modification annulable", lib["undo"]["label"] == "album Bel été", lib["undo"])
        await post("/api/edits", {"kind": "undo", **lib["undo"]})
        await sort()
        lib = await library()
        check("album d'origine revenu", album in {p[3] for p in lib["photos"]} and "Bel été" not in {p[3] for p in lib["photos"]})
        await post("/api/edits", {"kind": "undo", "edit": 999, "label": "autre"})
        await sort()
        check("annulation périmée refusée", [e["state"] for e in app.edits.list()] == ["refused"], app.edits.list())
        (work / "share" / "snapshot.db").unlink()
        app.library = None
        await sort()
        check("tri renvoyé si le Pi l'a perdu", len((await library())["photos"]) == len(lib["photos"]))

        print("--- Albums proposés")
        on_nas = {p[0] for p in (await library())["photos"]}
        with closing(sqlite3.connect(work / "photos.db")) as pc, pc:
            every = [r[0] for r in pc.execute("SELECT DISTINCT sha1 FROM photos WHERE hidden=0 AND bin<>1 AND taken_at IS NOT NULL AND path NOT LIKE '%.mp4' AND (keep=1 OR IFNULL(reason,'')<>'empty') ORDER BY sha1") if r[0] in on_nas]
            pc.execute("INSERT INTO stories(id, key, title, first, last, cover) VALUES(1, 'trip:test', 'Voyage', '2020-01-01', '2020-01-02', ?)", (every[0],))
            pc.executemany("INSERT INTO story_photos(story_id, sha1, chosen, score) VALUES(1,?,?,.5)", [(s, int(n < 3)) for n, s in enumerate(every)])
        await sort()

        async def story():
            lib = await library()
            found = next((s for s in lib["stories"] if s["key"] == "trip:test"), None)
            return found and {**found, "sha1": {lib["photos"][p[0]][0] for p in found["photos"]}, "texts": {lib["photos"][p[0]][0]: p[1] for p in found["photos"] if p[2]}}

        first = await story()
        check("album visible dans l'app", first and first["title"] == "Voyage" and first["sha1"] == set(every[:3]), first)
        async with http.get(PAGE + "/api/others", params={"story": "trip:test", "photo": every[0]}) as r:
            near = await r.json()
        check("remplacements proposés", near and {n[0] for n in near} <= set(every[3:]) and all(n[1] for n in near), near)
        for bad in ({"op": "resize", "count": 0}, {"op": "resize", "count": True}, {"op": "resize", "count": "5"}, {"op": "add", "photos": []}, {"op": "add", "photos": ["x"]},
                    {"op": "state", "text": "x"}, {"op": "title", "text": " "}, {"op": "drop"}, {"op": "replace", "old": every[0]}):
            check(f"changement d'album invalide refusé ({bad['op']})", (await post("/api/edits", {"kind": "story", "story": "trip:test", **bad}))[0] == 400)
        for body in ({"op": "title", "text": "Mon voyage"}, {"op": "caption", "photo": every[1], "text": "Au loch"}, {"op": "replace", "old": every[0], "new": every[3]},
                     {"op": "add", "photos": [every[4]]}, {"op": "remove", "photo": every[2]}, {"op": "state", "text": "kept"}):
            check(f"changement d'album accepté ({body['op']})", (await post("/api/edits", {"kind": "story", "story": "trip:test", **body}))[0] == 200)
        await post("/api/edits", {"kind": "story", "story": "perdu", "op": "title", "text": "x"})
        await sort()
        now = await story()
        check("changements appliqués par le PC", now["title"] == "Mon voyage" and now["state"] == "kept" and now["sha1"] == {every[1], every[3], every[4]} and now["texts"] == {every[1]: "Au loch"}, now)
        check("album inconnu signalé", [e["message"] for e in app.edits.list() if e["kind"] == "story"] == ["Cet album n'existe plus."], app.edits.list())
        await post("/api/edits", {"kind": "story", "story": "trip:test", "op": "resize", "count": 1})
        await sort()
        check("nombre réduit : les choix de l'utilisateur restent", (await story())["sha1"] == {every[1], every[3], every[4]})
        async with http.get(PAGE + "/stories.js") as r:
            check("script de la page servi", r.status == 200 and "javascript" in r.content_type)
        async with http.get(PAGE + "/stories.py") as r:
            check("autre fichier non servi", r.status == 404)

        print("--- Sécurité")
        async with http.get(LAN + "/agent/todo") as r:
            check("agent sans jeton refusé", r.status == 401)
        async with http.get(LAN + "/api/state") as r:
            check("page non servie sur le réseau", r.status == 401)
        async with http.get(f"{LAN}/tv/mauvaise/{sha(photos[0])}.jpg") as r:
            check("image TV sans la bonne clé refusée", r.status == 404)
        async with http.get(f"{LAN}/tv/{app.tv_key}/{sha(photos[0])}.jpg") as r:
            check("image TV servie avec la clé", r.status == 200 and r.content_type == "image/jpeg")
        print("--- Vidéos sur la TV")
        clip = sha(video)
        real_original, real_ha, real_sleep, played = app.original, app.ha, asyncio.sleep, []

        async def tv_original(sha1):
            if sha1 == "f" * 40:
                raise web.HTTPBadGateway(text="perdue")
            return video, video.name

        async def tv_ha(method, path, body=None):
            if method == "POST":
                played.append((body["media_content_type"], body["media_content_id"].rsplit("/", 1)[1]))
                return {}
            tv_ha.polls += 1
            return {"state": "playing" if tv_ha.polls % 3 else "idle", "attributes": {"app_id": server.CAST_APP}}

        tv_ha.polls = 0
        app.original, app.ha = tv_original, tv_ha
        asyncio.sleep = lambda s: real_sleep(0)
        one = sha(photos[0])
        await asyncio.wait_for(app.run_tv("media_player.x", ["f" * 40, clip, one, clip], 5, LAN, {clip: True, "f" * 40: True}), 10)
        asyncio.sleep = real_sleep
        check("diaporama : vidéo, photo, vidéo, et vidéo illisible sautée", played == [
            ("video/mp4", clip + ".mp4"), ("image/jpeg", one + ".jpg"), ("video/mp4", clip + ".mp4")], played)
        async with http.get(f"{LAN}/tv/{app.tv_key}/{clip}.mp4", headers={"Range": "bytes=0-9"}) as r:
            check("vidéo servie par morceaux à la TV", r.status == 206 and r.content_type == "video/mp4" and len(await r.read()) == 10, r.status)
        async with http.get(f"{LAN}/tv/mauvaise/{clip}.mp4") as r:
            check("vidéo TV sans la bonne clé refusée", r.status == 404)
        app.original, app.ha = real_original, real_ha
        check("demande d'un autre site refusée", (await post("/api/tv/stop", {}, headers={}))[0] == 403)
        server.ALLOWED_IP = "172.30.32.2"
        async with http.get(PAGE + "/api/state") as r:
            check("accès direct hors HA refusé", r.status == 403)
        server.ALLOWED_IP = "127.0.0.1"
        for bad in ("../../data/tv_key", "/etc/passwd", "a/../../x.jpg"):
            try:
                async for _ in app.nas.get(bad):
                    pass
                check(f"verrou NAS : {bad}", False)
            except nas_module.NasError:
                check(f"verrou NAS refuse {bad}", True)
        for words in (["rm", "x"], ["put", "eA==", "zz", "1"], [""]):
            p = await app.nas._start(words)
            await p.communicate()
            check(f"verrou NAS refuse « {words[0]} »", p.returncode != 0)
        damaged = await app.nas._start(["put", app.nas._name("Vacances/abime.jpg"), "0" * 32, "1"], asyncio.subprocess.PIPE)
        out, _ = await damaged.communicate(b"abc")
        check("copie abîmée rejetée et effacée", out.strip() == b"DAMAGED" and not list((NAS / "Vacances").glob("abime*")), out)
        status = await app.nas.status()
        check("état du NAS lu", "space_free" in status and "drift_min" in status, status)
        from sensors import entities
        keys = [e[2] for e in entities(app.state(), {**status, "smart_health": "PASSED", "smart_5": 3})]
        check("capteurs construits sans doublon", len(keys) == len(set(keys)))
        value = {e[2]: e[4] for e in entities(app.state(), {"smart_health": "PASSED", "smart_5": 3})}
        check("secteurs abîmés = problème signalé", value["nas_disque"] == "ON")
        entities(app.state(), {})

        print("--- Suivi de l'agent")
        kinds = [e["kind"] for e in app.agent["events"]]
        check("le vrai agent a raconté son tri", "tri" in kinds and "trie" in kinds, app.agent)
        import time
        sent = []

        class Broker:
            is_connected = staticmethod(lambda: True)
            publish = staticmethod(lambda topic, body, **k: sent.append((topic, body, k)))
        app.publisher.client = Broker
        app.news.clear()

        async def report(events, busy=False, **more):
            sent.clear()
            async with http.post(LAN + "/agent/report", headers={"Authorization": f"Bearer {TOKEN}"}, json={
                    "events": events, "problems": [], "cloud": {"busy": busy, "done": 3, "total": 4, "checked": time.time(), "failed": 0}, **more}) as r:
                return r.status, [json.loads(b) for t, b, _ in sent if t == "phototheque/agent_evenement/state"], dict((t, b) for t, b, _ in sent)
        now = int(time.time() * 1000) + 10000
        one = {"id": now, "kind": "nouvelles", "title": "Nouvelles photos", "message": "3 photos"}
        status_code, fired, topics = await report([one], True)
        check("nouvelle étape = un événement", status_code == 200 and [f["event_type"] for f in fired] == ["nouvelles"] and fired[0]["message"] == "3 photos", fired)
        check("événement non gardé par le serveur MQTT", not any(k.get("retain") for t, _, k in sent if t == "phototheque/agent_evenement/state"))
        check("avancement de la copie", topics["phototheque/onedrive_progression/state"] == "75" and topics["phototheque/onedrive/state"] == "Copie : 3/4", topics)
        check("journal en attribut", json.loads(topics["phototheque/agent_journal/attributes"])["journal"][0]["titre"] == "Nouvelles photos")
        config = json.loads(topics["homeassistant/event/phototheque/agent_evenement/config"])
        check("événement déclaré à Home Assistant", "copie" in config["event_types"] and config["state_topic"] == "phototheque/agent_evenement/state")
        check("même journal renvoyé = silence", not (await report([one]))[1])
        old = {**one, "id": now - 20 * 3600 * 1000}
        app.agent["events"] = []
        check("vieille nouvelle = silence", not (await report([old]))[1])
        app.listed_ok = True
        await report([one], relist=True)
        check("copie finie = NAS relu tout de suite", app.listed_ok is False)
        check("genre inconnu refusé", (await report([{**one, "kind": "x"}]))[0] == 400)

        from sensors import nas_work
        app.nas_online = True
        await report([one])
        app.listed_ok = True
        base = app.state()
        base["to_send"] = 0
        work_of = lambda cloud=None, check=None, **more: nas_work({**base, "agent": {"cloud": cloud or {}, "check": check or {}}, **more})
        check("rien à faire = NAS inutile", work_of() is None)
        check("photos du PC en attente", work_of({"waiting": 3}) == "3 photos à copier")
        check("photo déposée sur le Pi en attente", work_of(to_send=1) == "1 photo à copier")
        check("copie en cours", work_of({"busy": 1, "done": 4, "total": 4}) == "1 photo à copier")
        check("contrôle à faire, puis en cours", work_of(None, {"due": 1}) == "Contrôle à faire" and work_of(None, {"busy": 1, "due": 1}) == "Contrôle en cours")
        check("dossiers à relire après une copie", work_of(nas_listed=False) == "Lecture des dossiers" and work_of(nas_listed=False, nas=False) is None)
        check("PC éteint = rien ne s'allume", work_of({"waiting": 3}, {"due": 1}, pc=False, to_send=5) is None)
        _, _, topics = await report([one], nas={"busy": False, "due": False, "last": 1798000000.0, "files": 12, "reread": 2, "bytes": 5e9, "problem": None})
        check("contrôle publié", topics["phototheque/nas_controle/state"].startswith("2026-12-") and json.loads(topics["phototheque/nas_controle/attributes"]) == {"fichiers": 12, "relus": 2, "go_relus": 5.0, "probleme": None}, topics)
        app.pc_job = "Tri : 50/200"
        value = {e[2]: e[4] for e in entities(app.state(), {})}
        check("avancement du tri", value["agent_progression"] == 25, value)
        app.pc_seen = 0
        value = {e[2]: e[4] for e in entities(app.state(), {})}
        check("PC éteint : rien en cours", value["agent_progression"] is None and value["onedrive"] == "PC éteint", value)
        print("--- Recherche en français")
        import search
        said = {"Zélie à la plage en 2018": ("la plage", ["Zélie"], [2018], []), "zelie": ("", ["Zélie"], [], []), "photos de Zélie et Hugo": ("", ["Hugo", "Zélie"], [], []),
                "un gâteau d'anniversaire": ("un gâteau d'anniversaire", [], [], []), "la neige en mars": ("la neige", [], [], [3]), "Août 2020": ("", [], [2020], [8]),
                "un chien sur mars": ("un chien sur mars", [], [], []), "le zelieville": ("le zelieville", [], [], []), "le cœur de Zoé Lou": ("le cœur", ["Zoé Lou"], [], [])}
        for text, wanted in said.items():
            got = search.understand(text, ["Zélie", "Hugo", "Zoé", "Zoé Lou"])
            check(f"phrase comprise ({text})", (got[0], sorted(got[1]), got[2], got[3]) == wanted, got)
        check("descriptions envoyées par le PC", app.search.tag() and app.search.vectors.stat().st_size % search.ROW == 0, app.search.tag())
        check("modèle absent : message clair", (await post("/api/search", {"text": "un arbre"}))[0] == 503)
        (work / "share" / "models").mkdir(exist_ok=True)
        for here, there in (("fr_text.onnx", "text.onnx"), ("fr_tokenizer.json", "tokenizer.json"), ("fr_dense.safetensors", "dense.safetensors")):
            shutil.copy(agent.parent / "models" / here, work / "share" / "models" / there)
        check("fichiers du modèle conformes", all(hashlib.sha256((work / "share" / "models" / n).read_bytes()).hexdigest() == w for n, (_, w) in search.FILES.items()))
        os.environ["SEARCH_PYTHON"] = str(agent_python)
        check("recherche réveillée d'avance", (await post("/api/search", {"text": ""}))[0] == 200 and app.search.process)
        known = {p[0] for p in (await library())["photos"]} | {sha(photos[5])}  # this one left the NAS: the page hides it
        status, answer = await post("/api/search", {"text": "un paysage de montagne"})
        check("recherche par mots", status == 200 and answer["photos"] and len(answer["photos"]) == len(set(answer["photos"])) and set(answer["photos"]) <= known, answer)
        with closing(sqlite3.connect(work / "photos.db")) as pc:
            clip = dict(pc.execute("SELECT sha1, clip FROM photos"))
        code = "import sys,sqlite3,numpy as np;sys.path.insert(0,sys.argv[1]);import server;v=server.FrenchSearch().embed('un paysage de montagne');r=dict(sqlite3.connect(sys.argv[2]).execute('SELECT sha1,clip FROM photos WHERE clip IS NOT NULL'));print(' '.join(sorted(r,key=lambda s:-(np.frombuffer(r[s],np.float32)@v))))"
        p = await asyncio.create_subprocess_exec(str(agent_python), "-c", code, str(agent.parent), str(work / "photos.db"), stdout=asyncio.subprocess.PIPE)
        order = [s for s in (await p.communicate())[0].decode().split() if s in set(answer["photos"])]
        check("même ordre que sur le PC", order == answer["photos"], (order, answer["photos"]))
        status, answer = await post("/api/search", {"text": "un paysage avec Tom"})
        lib = await library()
        tom = {lib["photos"][i][0] for g in lib["people"] if g["name"] == "Tom" for i in g["photos"]}
        check("recherche limitée à une personne", tom and set(answer["photos"]) == tom and answer["text"] == "un paysage", answer)
        status, answer = await post("/api/search", {"text": "août 2025"})
        check("recherche par date", answer["photos"] and all(p[1].startswith("2025-08") for p in lib["photos"] if p[0] in answer["photos"]), answer)
        check("année sans photo", (await post("/api/search", {"text": "un arbre en 1950"}))[1]["photos"] == [])
        app.search.process.kill()
        await app.search.process.wait()
        check("relancée après un arrêt", (await post("/api/search", {"text": "un arbre"}))[0] == 200)
        search.IDLE_S, sleep = -1, asyncio.sleep
        idle = asyncio.create_task(app.search.keep_ready(None))
        asyncio.sleep = lambda s: sleep(0.01)
        for _ in range(100):
            await sleep(0.05)
            if app.search.process is None:
                break
        idle.cancel()
        asyncio.sleep = sleep
        check("mémoire rendue après usage", app.search.process is None)
        async with http.put(LAN + "/agent/vectors", data=b"abc", headers={"Authorization": f"Bearer {TOKEN}"}) as r:
            check("description abîmée refusée", r.status == 400 and app.search.tag())
        async with http.put(LAN + "/agent/vectors", data=b"abc") as r:
            check("description sans jeton refusée", r.status == 401)

        print("--- Arrêt du NAS")
        said, tool = [], work / "off.sh"
        tool.write_text(f'#!/bin/sh\nsleep 1\nmv "{unix(NAS)}" "{unix(OFF)}"\n', newline="\n")
        app.publisher.reply = lambda text, topic=None: said.append((topic, text))
        nap, plain = asyncio.sleep, app.nas.command
        asyncio.sleep = lambda s: nap(min(s, 0.5))
        await app.order("phototheque/nas/eteindre", "")
        check("arrêt refusé si la clé ne le permet pas", said == [("phototheque/nas/arret", "echec : refused")] and NAS.is_dir(), said)
        app.nas.command = [*plain[:3], f"--off={unix(tool)}", plain[3]]
        await app.order("phototheque/nas/eteindre", "")
        check("arrêt : « eteint » seulement une fois le NAS parti", said[-1][1] == "eteint" and not NAS.is_dir() and OFF.is_dir(), said)
        await app.order("phototheque/nas/eteindre", "")
        check("arrêt d'un NAS déjà éteint", said[-1][1] == "eteint" and len(said) == 3, said)
        power(True)
        tool.write_text("#!/bin/sh\nexit 0\n", newline="\n")
        try:
            await app.nas.off(limit=3)
            check("NAS toujours allumé signalé", False)
        except nas_module.NasError as error:
            check("NAS toujours allumé signalé", "toujours" in str(error), error)
        async def ping(values=iter([64, 64, None, 99, 64, 98, 98])):
            return next(values)
        app.nas.ttl = ping  # one 99 alone is not enough, and a router on the way takes one off
        await app.order("phototheque/nas/eteindre", "")
        check("« pret » seulement après deux signaux de suite", said[-1][1] == "pret" and next(ping.__defaults__[0], "fini") == "fini", said)
        marker = work / "lance"
        tool.write_text(f'#!/bin/sh\ntouch "{unix(marker)}"\n', newline="\n")
        async def silent():
            return None

        async def odd():
            return 120
        app.nas.ttl = silent
        await app.order("phototheque/nas/eteindre", "")
        await nap(1)
        check("ping illisible : rien n'est arrêté", said[-1][1].startswith("echec : le NAS ne répond pas au ping") and not marker.exists(), said)
        app.nas.ttl = odd
        try:
            await app.nas.off(limit=2)
            check("autre valeur de ping : jamais « pret »", False)
        except nas_module.NasError as error:
            check("autre valeur de ping : jamais « pret »", "toujours" in str(error), error)
        del app.nas.ttl
        asyncio.sleep, app.nas.command = nap, plain
        del app.publisher.reply

        print("--- Souvenirs du jour")
        from datetime import date as day_of
        import memories
        file, h = work / "souvenirs.db", lambda n: f"{n:040x}"
        with contextlib.closing(sqlite3.connect(file)) as db, db:
            db.executescript("CREATE TABLE photos(sha1, path, bytes, taken_at, sure, album, place, burst, best, dark); CREATE TABLE people(id, name, face, ref);"
                             "CREATE TABLE presence(person, sha1); CREATE TABLE junk(sha1, kind);")
            add = lambda n, taken, name="a.jpg", sure=1, burst=None, best=0, dark=0: db.execute(
                "INSERT INTO photos VALUES(?,?,1,?,?,NULL,'Lyon (Rhône)',?,?,?)", (h(n), name, taken, sure, burst, best, dark))
            add(1, "2018-12-23 10:00:00"), add(2, "2018-12-23 11:00:00", burst=1, best=1), add(3, "2018-12-23 11:00:01", burst=1), add(4, "2025-12-23 09:00:00", "v.mp4")
            add(5, "2026-12-23 09:00:00"), add(6, "2020-12-23 09:00:00", sure=0), add(7, "2020-12-23 09:00:00", dark=1), add(8, "2020-12-23 09:00:00"), add(9, "2020-12-24 09:00:00")
            db.execute("INSERT INTO junk VALUES(?, 'capture')", (h(8),))
            db.execute("INSERT INTO people VALUES(1, 'Zelie', NULL, 'f1')"), db.execute("INSERT INTO presence VALUES(1, ?)", (h(2),))
        found = memories.of_day(file, day_of(2026, 12, 23))
        check("souvenirs : les bonnes photos, dans l'ordre", found["photos"] == [h(1), h(2), h(4)] and found["years"] == [2025, 2018], found)
        check("souvenirs : photo d'une personne connue, texte", found["cover"] == h(2) and found["title"] == "Il y a 8 ans" and found["message"].endswith("2018 : 2 photos (Zelie · Lyon (Rhône))"), found)
        check("souvenirs : photo jetée retirée, jour vide", memories.of_day(file, day_of(2026, 12, 23), {h(2)})["cover"] == h(1) and memories.of_day(file, day_of(2026, 1, 1)) is None)
        sent.clear()
        picture = work / "image.jpg"
        picture.write_bytes(b"jpeg")
        app.publisher.announced = False
        await app.publisher.publish({**app.state(), "memories": found}, {}, picture)
        topics = {t: b for t, b, _ in sent}
        config = json.loads(topics["homeassistant/image/phototheque/souvenir/config"])
        check("souvenirs : capteur et image publiés", topics["phototheque/souvenirs/state"] == "3" and topics["phototheque/souvenir/image"] == b"jpeg"
              and config["image_topic"] == "phototheque/souvenir/image" and "state_topic" not in config, config)
        sent.clear()
        await app.publisher.publish({**app.state(), "memories": found}, {}, picture)
        check("souvenirs : image non renvoyée sans raison", not any(t == "phototheque/souvenir/image" for t, _, _ in sent))
        started = []

        async def fake_tv(player, photos, seconds, shuffle=False):
            started.append((player, photos))
        app.memories_of_today, app.start_tv = lambda: found, fake_tv
        await app.order("x", "media_player.salon")
        app.memories_of_today = lambda: None
        await app.order("x", "media_player.salon")
        check("souvenirs : TV lancée, sauf jour vide", started == [("media_player.salon", found["photos"])], started)
        app.memories_of_today = lambda: server.App.memories_of_today(app)
        app.memories_of_today()
        check("souvenirs : lus dans la vraie photothèque", app.memory_key is not None)
    print("échecs :", failures)
    sys.exit(bool(failures))


asyncio.run(main())
