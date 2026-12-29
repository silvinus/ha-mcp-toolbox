"""What the Pi knows about every photo: where it is, and what is still to be done with it.

A dropped photo keeps its local copy until BOTH are true: the NAS holds a verified copy, and the PC has sorted it.
"""
import sqlite3
import time
from pathlib import Path, PurePosixPath

PHOTOS = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
VIDEOS = {".mp4", ".mov", ".3gp", ".avi", ".mkv", ".m4v"}
MEDIA = PHOTOS | VIDEOS
MINIATURES = "thumbs"  # tiny copies made by the old NAS gallery


class StoreError(ValueError):
    """Refused; the message is shown to the user."""


def is_media(path):
    pure = PurePosixPath(path)
    return pure.suffix.lower() in MEDIA and MINIATURES not in pure.parts[:-1] and not pure.name.startswith("._")


def clean_name(text):
    """One safe path component, valid on the NAS and on Windows."""
    text = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in str(text)).strip(" .")
    if len(text) > 120:
        suffix = PurePosixPath(text).suffix[:10]
        text = text[: 120 - len(suffix)] + suffix
    return text


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "state.db")
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, bytes INTEGER NOT NULL, mtime INTEGER NOT NULL,"
            " sha1 TEXT, md5 TEXT, local INTEGER NOT NULL DEFAULT 0, on_nas INTEGER NOT NULL DEFAULT 0,"
            " sorted INTEGER NOT NULL DEFAULT 0, missing INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS files_sha1 ON files(sha1)")
        self.db.execute("CREATE TABLE IF NOT EXISTS favorites(sha1 TEXT PRIMARY KEY, at REAL NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS off_frame(sha1 TEXT PRIMARY KEY)")  # refused for the photo frame
        self.db.execute("CREATE TABLE IF NOT EXISTS films(year INTEGER PRIMARY KEY, music TEXT NOT NULL, at REAL NOT NULL, error TEXT)")  # asked to the PC

    def favorites(self):
        return [r[0] for r in self.db.execute("SELECT sha1 FROM favorites ORDER BY at DESC")]

    def favorite(self, sha1, on):
        with self.db:
            if on:
                self.db.execute("INSERT OR IGNORE INTO favorites VALUES(?,?)", (sha1, time.time()))
            else:
                self.db.execute("DELETE FROM favorites WHERE sha1=?", (sha1,))

    def off_frame(self):
        return {r[0] for r in self.db.execute("SELECT sha1 FROM off_frame")}

    def set_off_frame(self, sha1, off):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO off_frame VALUES(?)" if off else "DELETE FROM off_frame WHERE sha1=?", (sha1,))

    def local_file(self, sha1):
        return self.inbox / sha1

    def known(self, sha1):
        row = self.db.execute("SELECT path FROM files WHERE sha1=? AND missing=0", (sha1,)).fetchone()
        return row[0] if row else None

    def free_path(self, path, sha1):
        """The wanted path, or a variant when another photo already has that name."""
        taken = self.db.execute("SELECT 1 FROM files WHERE path=? COLLATE NOCASE", (path,)).fetchone()
        return str(PurePosixPath(path).with_stem(f"{PurePosixPath(path).stem} ({sha1[:6]})")) if taken else path

    def drop(self, file, path, sha1, md5, mtime):
        """Takes over a complete uploaded file."""
        file, path = Path(file), self.free_path(path, sha1)
        size = file.stat().st_size
        file.replace(self.local_file(sha1))
        with self.db:
            self.db.execute(
                "INSERT INTO files(path, bytes, mtime, sha1, md5, local, added) VALUES(?,?,?,?,?,1,?)",
                (path, size, int(mtime), sha1, md5, time.time()))
        return path

    def nas_listing(self, listing):
        """Applies a complete listing of the NAS. Returns a warning when it looks wrong, and then changes nothing."""
        found = {p: v for p, v in listing.items() if is_media(p)}
        rows = {r["path"]: r for r in self.db.execute("SELECT * FROM files")}
        gone = [p for p, r in rows.items() if r["on_nas"] and not r["missing"] and p not in found]
        present = sum(r["on_nas"] and not r["missing"] for r in rows.values())
        if len(gone) > max(50, present // 5):
            return f"{len(gone)} photos sur {present} ont disparu du NAS d'un coup : je ne tiens pas compte de cette liste."
        now = time.time()
        with self.db:
            for path, (size, mtime) in found.items():
                row = rows.get(path)
                if row is None:
                    self.db.execute("INSERT INTO files(path, bytes, mtime, on_nas, added) VALUES(?,?,?,1,?)", (path, size, mtime, now))
                elif row["on_nas"] and row["bytes"] != size:  # replaced on the NAS: sort it again
                    self.db.execute("UPDATE files SET bytes=?, mtime=?, sha1=NULL, md5=NULL, sorted=0, missing=0 WHERE path=?", (size, mtime, path))
                elif row["on_nas"] and row["missing"]:
                    self.db.execute("UPDATE files SET missing=0 WHERE path=?", (path,))
                # A dropped photo is marked on_nas only by the checked transfer, never by a listing.
            self.db.executemany("UPDATE files SET missing=1 WHERE path=? AND local=0", [(p,) for p in gone])
            # Gone from the NAS while the Pi still holds it: send it again.
            self.db.executemany("UPDATE files SET on_nas=0 WHERE path=? AND local=1", [(p,) for p in gone])
        return None

    def to_send(self):
        return self.db.execute("SELECT * FROM files WHERE local=1 AND on_nas=0 ORDER BY added").fetchall()

    def sent(self, path):
        with self.db:
            self.db.execute("UPDATE files SET on_nas=1, missing=0 WHERE path=?", (path,))
        self.clean()

    def rename(self, path, sha1):
        """The NAS already has another photo under that name."""
        pure = PurePosixPath(path)
        new = str(pure.with_stem(f"{pure.stem} ({sha1[:10]})"))
        with self.db:
            self.db.execute("UPDATE files SET path=?, sorted=0 WHERE path=?", (new, path))
        return new

    def to_sort(self, nas_online, limit=100_000):
        """Photos the PC can get now: from the Pi first, otherwise from the NAS when it is on."""
        where = "sorted=0 AND missing=0" + ("" if nas_online else " AND local=1")
        return self.db.execute(f"SELECT path, bytes, mtime, sha1, local FROM files WHERE {where} ORDER BY local DESC, path LIMIT ?", (limit,)).fetchall()

    def sorted_by_pc(self, items):
        with self.db:
            for path, size in items:
                self.db.execute("UPDATE files SET sorted=1 WHERE path=? AND bytes=?", (path, size))
        self.clean()

    def clean(self):
        """Frees the local copies that are no longer needed."""
        done = self.db.execute("SELECT path, sha1 FROM files WHERE local=1 AND on_nas=1 AND sorted=1").fetchall()
        for row in done:
            with self.db:
                self.db.execute("UPDATE files SET local=0 WHERE path=?", (row["path"],))
            self.local_file(row["sha1"]).unlink(missing_ok=True)

    def missing(self):
        return {r[0] for r in self.db.execute("SELECT path FROM files WHERE missing=1")}

    def counts(self):
        row = self.db.execute(
            "SELECT COUNT(*) total, IFNULL(SUM(local),0) local, IFNULL(SUM(local=1 AND on_nas=0),0) to_send,"
            " IFNULL(SUM(sorted=0),0) to_sort, IFNULL(SUM(CASE WHEN local=1 THEN bytes END),0) local_bytes,"
            " MIN(CASE WHEN local=1 THEN added END) oldest"
            " FROM files WHERE missing=0").fetchone()
        return dict(row)

    def waiting(self, limit=200):
        return [dict(r) for r in self.db.execute(
            "SELECT path, bytes, sha1, on_nas, sorted, added FROM files WHERE local=1 ORDER BY added DESC LIMIT ?", (limit,))]
