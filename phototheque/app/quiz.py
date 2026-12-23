"""Questions about the photos of the family, made from the sorted library on the Pi."""
import random
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import PurePosixPath

from store import VIDEOS

FULL = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def age(born, taken):
    """Whole years between two ISO dates."""
    a, b = date.fromisoformat(born[:10]), date.fromisoformat(taken[:10])
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def age_text(born, taken):
    years = age(born, taken)
    if years >= 2:
        return f"{years} ans"
    a, b = date.fromisoformat(born[:10]), date.fromisoformat(taken[:10])
    months = (b.year - a.year) * 12 + b.month - a.month - (b.day < a.day)
    return "" if months < 0 else f"{months} mois" if months >= 1 else "naissance"


def has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone() is not None


def growing(file, hidden=()):
    """People with one good portrait a year: [{"person", "name", "years": [{"year", "sha1", "x", "y", "size", "text"}]}]."""
    with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
        if not has(db, "growing"):
            return []
        found = {}
        for person, name, born, year, sha1, taken, x, y, size in db.execute(
                "SELECT person, name, born, year, sha1, taken_at, x, y, size FROM growing JOIN people ON people.id=person ORDER BY person, year"):
            if sha1 not in hidden:
                found.setdefault(person, {"person": person, "name": name, "years": []})["years"].append(
                    {"year": year, "sha1": sha1, "x": x, "y": y, "size": size, "text": age_text(born, taken) if born else "", "age": age(born, taken) if born else None})
    return [g for g in found.values() if len(g["years"]) >= 3]


def _with_others(rng, right, others, count=4):
    options = [right, *rng.sample(others, count - 1)]
    rng.shuffle(options)
    return options, options.index(right)


def questions(file, count=10, hidden=(), rng=None):
    """[{"sha1", "face": {"person", "year"} or None, "text", "options", "answer", "more"}]"""
    rng = rng or random.Random()
    with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
        junk = "AND sha1 NOT IN (SELECT sha1 FROM junk)" if has(db, "junk") else ""
        rows = db.execute(f"SELECT sha1, path, taken_at, place FROM photos WHERE sure=1 AND dark=0 AND (burst IS NULL OR best=1) {junk}").fetchall()
        shown = {r[0] for r in db.execute("SELECT sha1 FROM presence JOIN people ON people.id=person WHERE name IS NOT NULL")}
        sizes = dict(db.execute("SELECT name, COUNT(*) FROM presence JOIN people ON people.id=person WHERE name IS NOT NULL GROUP BY person"))
    rows = [r for r in rows if r[0] not in hidden and PurePosixPath(r[1]).suffix.lower() not in VIDEOS]
    known = [r for r in rows if r[0] in shown] or rows  # somebody to recognise makes a better question
    years = sorted({int(r[2][:4]) for r in rows})
    places = [p for p, n in Counter(r[3] for r in rows if r[3]).items() if n >= 3]
    names = [n for n, c in sizes.items() if c >= 20]
    people = growing(file, hidden)
    when = lambda r: f"{int(r[2][8:10])} {FULL[int(r[2][5:7]) - 1]} {r[2][:4]}"

    def one_of(some, by):
        """Each year or place has the same chance, then each day: one busy day must not fill the quiz."""
        for of in (by, lambda r: r[2][:10]):
            groups = {}
            for r in some:
                groups.setdefault(of(r), []).append(r)
            some = groups[rng.choice(sorted(groups))]
        return rng.choice(some)

    def of_year():
        row = one_of(known, lambda r: r[2][:4])
        right = int(row[2][:4])
        near = sorted((y for y in years if y != right), key=lambda y: (abs(y - right), y))[:6]
        options = sorted([right, *rng.sample(near, 3)])
        return {"sha1": row[0], "text": "En quelle année ?", "options": [str(o) for o in options], "answer": options.index(right), "more": f"{when(row)}{' · ' + row[3] if row[3] else ''}"}

    def of_place():
        there = [r for r in rows if r[3] in places]
        row = one_of([r for r in there if r[0] in shown] or there, lambda r: r[3])
        options, answer = _with_others(rng, row[3], [p for p in places if p != row[3]])
        return {"sha1": row[0], "text": "C’était où ?", "options": options, "answer": answer, "more": when(row)}

    def of_person():
        one = rng.choice([g for g in people if g["name"] in names])
        portrait = rng.choice(one["years"])
        options, answer = _with_others(rng, one["name"], [n for n in names if n != one["name"]])
        return {"sha1": portrait["sha1"], "face": {"person": one["person"], "year": portrait["year"]}, "text": "Qui est-ce ?", "options": options, "answer": answer,
                "more": f"En {portrait['year']}{', ' + portrait['text'] if portrait['text'] else ''}"}

    def of_age():
        one = rng.choice([g for g in people if any(y["age"] is not None and y["age"] >= 1 for y in g["years"])])
        portrait = rng.choice([y for y in one["years"] if y["age"] is not None and y["age"] >= 1])
        right = portrait["age"]
        options = sorted([right, *rng.sample([a for a in range(max(right - 3, 1), right + 5) if a != right], 3)])
        return {"sha1": portrait["sha1"], "face": {"person": one["person"], "year": portrait["year"]}, "text": f"Quel âge a {one['name']} ici ?",
                "options": [f"{a} an{'s' if a > 1 else ''}" for a in options], "answer": options.index(right), "more": f"En {portrait['year']}"}

    kinds = [of_year] * (len(years) >= 4) * 4 + [of_place] * (len(places) >= 4) * 3 + [of_person] * (len(names) >= 4 and any(g["name"] in names for g in people)) * 3
    kinds += [of_age] * any(y["age"] is not None and y["age"] >= 1 for g in people for y in g["years"])
    day = {r[0]: r[2][:10] for r in rows}
    found, used = [], set()
    for _ in range(count * 20 if kinds and rows else 0):
        one = rng.choice(kinds)()
        if one["sha1"] not in used and day.get(one["sha1"]) not in used:
            used.update((one["sha1"], day.get(one["sha1"], one["sha1"])))
            found.append({"face": None, **one})
            if len(found) == count:
                break
    return found
