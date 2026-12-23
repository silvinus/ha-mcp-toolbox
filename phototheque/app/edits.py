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
    if kind == "undo":
        return kind, {"edit": int(request["edit"]), "label": str(request["label"])[:200]}
    raise ValueError("kind")


class Edits:
    def __init__(self, db):
        self.db = db
        db.execute(
            "CREATE TABLE IF NOT EXISTS edits(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,"
            " body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', message TEXT, at REAL NOT NULL)")

    def add(self, request):
        kind, body = checked(request)
        with self.db:
            last = self.db.execute("SELECT * FROM edits ORDER BY seq DESC LIMIT 1").fetchone()
            # One answer after the other on the same person makes one entry, that can be undone as a whole.
            if last and last["state"] == "waiting" and last["kind"] == kind and kind in ("answers", "keep"):
                before = json.loads(last["body"])
                if kind == "answers" and before["ref"] == body["ref"] and len(before["answers"]) < MAX_PHOTOS:
                    before["answers"].update(body["answers"])
                    return self._update(last["seq"], before)
                if kind == "keep" and len(before["photos"]) < MAX_PHOTOS:
                    before["photos"] = list(dict.fromkeys(before["photos"] + body["photos"]))
                    return self._update(last["seq"], before)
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
        """What the PC must apply. Given again until it reports the result."""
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
