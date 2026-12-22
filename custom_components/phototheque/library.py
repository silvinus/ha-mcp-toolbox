"""Reads the sorted library left by the Photothèque app in /share. Nothing here writes."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
import hashlib
from pathlib import Path, PurePosixPath
import re
import sqlite3

SHA1 = re.compile(r"[0-9a-f]{40}")
VIDEOS = {".mp4", ".mov", ".3gp", ".avi", ".mkv", ".m4v"}
BIG = 300  # a longer list is split by year, then by month
MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
SECTIONS = {"memories": "Souvenirs", "people": "Personnes", "albums": "Albums", "dates": "Dates", "places": "Lieux"}


class LibraryError(Exception):
    """The message is shown to the user."""


@dataclass
class Node:
    """A folder, or a photo when `photo` is set."""

    key: str
    title: str
    photo: str | None = None
    cover: str | None = None  # sha1 of the picture shown on the folder
    face: int | None = None
    children: list[Node] = field(default_factory=list)


def short(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def plural(count, word):
    return f"{count} {word}{'s' if count > 1 else ''}"


def day(taken):
    return f"{int(taken[8:10])} {MONTHS[int(taken[5:7]) - 1]} {taken[:4]}"


def natural(text):
    return [int(p) if p.isdecimal() else p.casefold() for p in re.split(r"(\d+)", text)]


class Library:
    """The whole description is small (a few MB), so it is read again only when the file changes."""

    def __init__(self, root):
        self.root = Path(root)
        self.stamp = None

    def load(self):
        file = self.root / "snapshot.db"
        try:
            info = file.stat()
        except FileNotFoundError:
            raise LibraryError("Aucune photo triée pour l'instant : elles arriveront avec le premier tri du PC.") from None
        stamp = (info.st_mtime_ns, info.st_size)
        if stamp == self.stamp:
            return
        try:
            with closing(sqlite3.connect(f"{file.as_uri()}?mode=ro", uri=True)) as db:
                photos, seen = [], set()
                for sha1, path, taken, sure, album, place, best in db.execute(
                    "SELECT sha1, path, taken_at, sure, album, place, best FROM photos WHERE IFNULL(dark, 0)=0 ORDER BY taken_at, path"
                ):
                    # Of a burst only the best photo is listed. Videos need the NAS: they stay in the app.
                    if best and sha1 not in seen and PurePosixPath(path).suffix.lower() not in VIDEOS:
                        seen.add(sha1)
                        photos.append((sha1, taken, sure, album, place))
                people = db.execute("SELECT id, name FROM people WHERE name IS NOT NULL").fetchall()
                presence = {ident: {r[0] for r in db.execute("SELECT sha1 FROM presence WHERE person=?", (ident,))} for ident, _ in people}
        except sqlite3.Error as error:
            raise LibraryError("Le tri n'est pas lisible pour l'instant : réessaie dans une minute.") from error
        self.photos, self.people, self.presence, self.stamp = photos, people, presence, stamp

    # ----- pictures -----

    def picture(self, kind, sha1):
        """File of a photo: `view` fills a TV screen, `thumb` is the small one."""
        if kind not in ("thumb", "view") or not SHA1.fullmatch(sha1):
            return None
        file = self.root / kind / sha1[:2] / f"{sha1}.jpg"
        return file if file.is_file() else None

    def face(self, ident):
        try:
            with closing(sqlite3.connect(f"{(self.root / 'snapshot.db').as_uri()}?mode=ro", uri=True)) as db:
                row = db.execute("SELECT face FROM people WHERE id=? AND name IS NOT NULL", (ident,)).fetchone()
        except sqlite3.Error:
            return None
        return row[0] if row else None

    # ----- folders -----

    def browse(self, key, today=None):
        self.load()
        if not key:
            return Node("", "Photothèque", children=[Node(k, title) for k, title in SECTIONS.items()])
        section, *rest = key.split("/")
        if section not in SECTIONS or len(rest) > 3:
            raise LibraryError("Dossier inconnu.")
        if section == "memories":
            return self._memories(rest, today or date.today())
        if section == "dates":
            return self._split("dates", SECTIONS["dates"], [p for p in self.photos if p[2]], rest, force=True)
        groups = self._groups(section)
        if not rest:
            return Node(section, SECTIONS[section], children=[
                Node(f"{section}/{ident}", f"{title} · {len(photos)}", cover=photos[-1][0], face=int(ident) if section == "people" else None)
                for ident, title, photos in groups])
        for ident, title, photos in groups:
            if ident == rest[0]:
                return self._split(f"{section}/{ident}", title, photos, rest[1:])
        raise LibraryError("Ce dossier n'existe plus : reviens en arrière.")

    def _groups(self, section):
        """[(id, title, photos)], never empty ones."""
        if section == "people":
            found = [(str(i), name, [p for p in self.photos if p[0] in self.presence[i]]) for i, name in self.people]
            return sorted((g for g in found if g[2]), key=lambda g: -len(g[2]))
        column, by = (3 if section == "albums" else 4), {}
        for photo in self.photos:
            if photo[column]:
                by.setdefault(photo[column], []).append(photo)
        order = (lambda g: natural(g[1])) if section == "albums" else (lambda g: -len(g[2]))
        return sorted(((short(name), name, photos) for name, photos in by.items()), key=order)

    def _split(self, key, title, photos, rest, force=False):
        """Photos of a folder, or years then months when there are too many. `rest` is what was already opened."""
        prefix = "-".join(rest)
        if rest:
            if not re.fullmatch(r"\d{4}(-\d{2})?", prefix):
                raise LibraryError("Dossier inconnu.")
            photos, key = [p for p in photos if p[1].startswith(prefix)], "/".join((key, *rest))
            title = f"{title} · {MONTHS[int(rest[1]) - 1] + ' ' if len(rest) > 1 and 1 <= int(rest[1]) <= 12 else ''}{rest[0]}"
        if len(rest) == 2 or not (len(photos) > BIG or force and not rest):
            return Node(key, title, children=self._photos(photos))
        parts = {}
        for photo in photos:
            parts.setdefault(photo[1][5:7] if rest else photo[1][:4], []).append(photo)
        return Node(key, title, children=[
            Node(f"{key}/{part}", f"{(MONTHS[int(part) - 1] if rest else part).capitalize()} · {len(items)}", cover=items[-1][0])
            for part, items in sorted(parts.items(), reverse=not rest)])

    def _memories(self, rest, today):
        past = [p for p in self.photos if p[2] and int(p[1][:4]) < today.year and int(p[1][5:7]) == today.month]
        same = [p for p in past if int(p[1][8:10]) == today.day]
        photos, title = (same, "Ce jour-là") if same else (past, "Ce mois-ci, les autres années")
        if rest:
            photos = [p for p in photos if p[1][:4] == rest[0]]
            return Node(f"memories/{rest[0]}", f"{title} · {rest[0]}", children=self._photos(photos))
        years = {}
        for photo in photos:
            years.setdefault(photo[1][:4], []).append(photo)
        return Node("memories", title, children=[
            Node(f"memories/{year}", f"{year} · il y a {plural(today.year - int(year), 'an')}", cover=items[0][0])
            for year, items in sorted(years.items(), reverse=True)])

    @staticmethod
    def _photos(photos):
        return [Node(f"photo/{p[0]}", day(p[1]) if p[2] else "Sans date sûre", photo=p[0]) for p in photos]
