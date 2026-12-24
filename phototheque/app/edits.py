"""Answers given on the phone, kept on the Pi until the PC has applied them.

People are designated by one of their faces ("f12"), because the number of an unnamed group changes at each sorting.
"""
import json
import re
import secrets
import time

REF = re.compile(r"[pf]\d{1,12}")
SHA1 = re.compile(r"[0-9a-f]{40}")
MAX_PHOTOS = 5000
MAX_WAITING = 500
PAUSE_S, LONGEST_S = 20, 180


def _name(text, limit):
    text = " ".join(str(text or "").split())[:limit]
    if not text:
        raise ValueError("no name")
    return text


def _photo(sha1):
    if not SHA1.fullmatch(sha1):
        raise ValueError("photo")
    return sha1


def _ref(ref):
    if not REF.fullmatch(ref):
        raise ValueError("person")
    return ref


def _story(request):
    """A change to a suggested album."""
    op, body = request["op"], {"story": str(request["story"])[:500], "op": request["op"]}
    if op == "replace":
        return {**body, "old": _photo(request["old"]), "new": _photo(request["new"])}
    if op in ("remove", "cover"):
        return {**body, "photo": _photo(request["photo"])}
    if op == "add":
        photos = list(dict.fromkeys(_photo(s) for s in request["photos"]))
        if not 1 <= len(photos) <= 500:
            raise ValueError("photos")
        return {**body, "photos": photos}
    if op == "resize":
        count = request["count"]
        if type(count) is not int or not 1 <= count <= 1000:
            raise ValueError("count")
        return {**body, "count": count}
    if op == "title":
        return {**body, "text": _name(request["text"], 80)}
    if op == "caption":  # an empty text goes back to the automatic one
        return {**body, "photo": _photo(request["photo"]), "text": " ".join(str(request["text"]).split())[:160]}
    if op == "state" and request["text"] in ("proposed", "kept", "refused"):
        return {**body, "text": request["text"]}
    raise ValueError("op")


def checked(request):
    """(kind, body) of a request of the page, with nothing unexpected inside."""
    kind = request["kind"]
    if kind == "name":
        refs = list(dict.fromkeys(_ref(r) for r in request["refs"]))
        if not 1 <= len(refs) <= 20:
            raise ValueError("people")
        return kind, {"refs": refs, "name": _name(request["name"], 60)}
    if kind == "answers":
        answers = {_photo(s): v for s, v in request["answers"].items()}
        if not 1 <= len(answers) <= MAX_PHOTOS or any(not isinstance(v, bool) for v in answers.values()):
            raise ValueError("answers")
        return kind, {"ref": _ref(request["ref"]), "answers": answers}
    if kind in ("keep", "throw", "restore"):
        photos = list(dict.fromkeys(_photo(s) for s in request["photos"]))
        if not 1 <= len(photos) <= MAX_PHOTOS:
            raise ValueError("photos")
        return kind, {"photos": photos}
    if kind == "album":
        return kind, {"album": str(request["album"])[:500], "name": _name(request["name"], 80)}
    if kind == "story":
        return kind, _story(request)
    if kind == "move":  # it is somebody else
        photos = list(dict.fromkeys(_photo(s) for s in request["photos"]))
        if not 1 <= len(photos) <= MAX_PHOTOS or type(request["out"]) is not bool:
            raise ValueError("move")
        return kind, {"ref": _ref(request["ref"]), "to": _ref(request["to"]), "photos": photos, "out": request["out"]}
    if kind == "out":  # out of an album, a place, a date, or of the portraits of a person
        photos, what = list(dict.fromkeys(_photo(s) for s in request["photos"])), request["what"]
        if not 1 <= len(photos) <= MAX_PHOTOS or what not in ("album", "place", "date", "grow", "none:person", "none:album", "none:place") or type(request["out"]) is not bool:
            raise ValueError("out")
        return kind, {"what": what, "photos": photos, "out": request["out"], **({"ref": _ref(request["ref"])} if what == "grow" else {})}
    if kind == "put":  # in another album, or at another place
        photos, name = list(dict.fromkeys(_photo(s) for s in request["photos"])), request["to"]
        if not 1 <= len(photos) <= MAX_PHOTOS or request["what"] not in ("album", "place") or not isinstance(name, str) or not name.strip() or len(name) > 500:
            raise ValueError("put")
        return kind, {"what": request["what"], "to": name.strip(), "photos": photos}
    if kind == "pet":  # an animal to search, or to forget
        if type(request["remove"]) is not bool:
            raise ValueError("pet")
        ref = _ref(request["ref"]) if request.get("ref") else None
        if request["remove"]:
            if not ref:
                raise ValueError("pet")
            return kind, {"remove": True, "ref": ref, "name": _name(request["name"], 60)}
        since = request.get("since")
        if since is not None and (type(since) is not int or not 1950 <= since <= 2100):
            raise ValueError("since")
        return kind, {"remove": False, "ref": ref, "name": _name(request["name"], 60), "species": _name(request["species"], 40), "since": since,
                      **{k: " ".join(str(request.get(k) or "").split())[:40] for k in ("breed", "colour")}}
    if kind == "undo":
        return kind, {"edit": int(request["edit"]), "label": str(request["label"])[:200]}
    raise ValueError("kind")


class Edits:
    def __init__(self, db):
        self.db, self.touched = db, 0
        db.execute(
            "CREATE TABLE IF NOT EXISTS edits(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,"
            " body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', message TEXT, at REAL NOT NULL)")

    def add(self, request):
        kind, body = checked(request)
        self.touched = time.time()
        with self.db:
            last = self.db.execute("SELECT * FROM edits ORDER BY seq DESC LIMIT 1").fetchone()
            # One answer after the other on the same person makes one entry, that can be undone as a whole.
            if last and last["state"] == "waiting" and last["kind"] == kind and kind == "answers":
                before = json.loads(last["body"])
                if kind == "answers" and before["ref"] == body["ref"] and len(before["answers"]) < MAX_PHOTOS:
                    before["answers"].update(body["answers"])
                    return self._update(last["seq"], before)
            if last and last["state"] == "waiting" and last["kind"] == kind and kind in ("out", "move", "put"):
                before = json.loads(last["body"])
                if {**before, "photos": 0} == {**body, "photos": 0} and len(before["photos"]) + len(body["photos"]) <= MAX_PHOTOS:
                    before["photos"] = list(dict.fromkeys(before["photos"] + body["photos"]))
                    return self._update(last["seq"], before)
            # Photo after photo, « bin » and « keep » mixed: two entries, as long as no photo is in both.
            if kind in ("throw", "restore", "keep"):
                for old in self.db.execute("SELECT * FROM edits ORDER BY seq DESC").fetchall():
                    before = json.loads(old["body"])
                    if old["state"] == "waiting" and old["kind"] == kind and len(before["photos"]) + len(body["photos"]) <= MAX_PHOTOS:
                        before["photos"] = list(dict.fromkeys(before["photos"] + body["photos"]))
                        return self._update(old["seq"], before)
                    if old["kind"] not in ("throw", "restore", "keep") or set(before["photos"]) & set(body["photos"]):
                        break
            if self.db.execute("SELECT COUNT(*) FROM edits").fetchone()[0] >= MAX_WAITING:
                raise OverflowError
            self.db.execute("INSERT INTO edits(id, kind, body, at) VALUES(?,?,?,?)", (secrets.token_hex(12), kind, json.dumps(body), time.time()))

    def _update(self, seq, body):
        self.db.execute("UPDATE edits SET body=? WHERE seq=?", (json.dumps(body), seq))

    def cancel(self, ident):
        """Only what the PC has not received yet, or has refused."""
        with self.db:
            return self.db.execute("DELETE FROM edits WHERE id=? AND state<>'taken'", (ident,)).rowcount > 0

    def take(self):
        """What the PC must apply. Given again until it reports the result.

        While someone is sorting, waits for a pause: each delivery makes the PC send the whole library again."""
        first = self.db.execute("SELECT MIN(at) FROM edits WHERE state='waiting'").fetchone()[0]
        if first and time.time() - self.touched < PAUSE_S and time.time() - first < LONGEST_S and not self.db.execute("SELECT 1 FROM edits WHERE state='taken'").fetchone():
            return []
        with self.db:
            self.db.execute("UPDATE edits SET state='taken' WHERE state='waiting'")
        return [{"id": e["id"], "kind": e["kind"], **json.loads(e["body"])} for e in
                self.db.execute("SELECT * FROM edits WHERE state='taken' ORDER BY seq")]

    def done(self, results):
        with self.db:
            for ident, error in results:
                if error:
                    self.db.execute("UPDATE edits SET state='refused', message=? WHERE id=? AND state='taken'", (str(error)[:300], ident))
                else:
                    self.db.execute("DELETE FROM edits WHERE id=? AND state='taken'", (ident,))

    def list(self):
        return [{**json.loads(e["body"]), "id": e["id"], "kind": e["kind"], "state": e["state"], "message": e["message"]} for e in
                self.db.execute("SELECT * FROM edits ORDER BY seq")]
