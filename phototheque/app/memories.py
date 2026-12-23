"""What was photographed on this day, the other years: read from the sorted library on the Pi, so the PC may be off."""
import sqlite3
import zlib
from contextlib import closing
from pathlib import PurePosixPath

from store import VIDEOS


def of_day(file, day, hidden=()):
    """{"photos": sha1 from the oldest year to the latest, "years": [...], "cover": sha1 of a photo, "title", "message"}, or None."""
    with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
        junk = "AND sha1 NOT IN (SELECT sha1 FROM junk)" if db.execute("SELECT 1 FROM sqlite_master WHERE name='junk'").fetchone() else ""
        rows = db.execute(f"""SELECT sha1, path, substr(taken_at, 1, 4), place FROM photos WHERE sure=1 AND dark=0 AND substr(taken_at, 6, 5)=?
                              AND substr(taken_at, 1, 4)<? AND (burst IS NULL OR best=1) {junk} ORDER BY taken_at, path""",
                          (f"{day:%m-%d}", f"{day:%Y}")).fetchall()
        rows = [r for r in dict((r[0], r) for r in rows).values() if r[0] not in hidden]
        if not rows:
            return None
        people = {}
        for sha1, name in db.execute("SELECT presence.sha1, name FROM presence JOIN people ON people.id=person WHERE name IS NOT NULL AND name<>'' "
                                     "AND presence.sha1 IN (SELECT sha1 FROM photos WHERE substr(taken_at, 6, 5)=?)", (f"{day:%m-%d}",)):
            people.setdefault(sha1, []).append(name)
    stills = [r for r in rows if PurePosixPath(r[1]).suffix.lower() not in VIDEOS]
    chosen = [r for r in stills if r[0] in people] or stills or rows
    cover = chosen[zlib.crc32(day.isoformat().encode()) % len(chosen)]  # the same one all day
    years = {}
    for sha1, _, year, place in rows:
        one = years.setdefault(int(year), {"year": int(year), "count": 0, "people": {}, "places": {}})
        one["count"] += 1
        for name in people.get(sha1, ()):
            one["people"][name] = one["people"].get(name, 0) + 1
        if place:
            one["places"][place] = one["places"].get(place, 0) + 1
    first = lambda counts, n: [k for k, _ in sorted(counts.items(), key=lambda c: (-c[1], c[0]))[:n]]
    lines = []
    for one in sorted(years.values(), key=lambda y: -y["year"]):
        one.update(people=first(one["people"], 3), places=first(one["places"], 1))
        about = " · ".join([", ".join(one["people"])] * bool(one["people"]) + one["places"])
        lines.append(f"{one['year']} : {one['count']} photo{'s' if one['count'] > 1 else ''}{' (' + about + ')' if about else ''}")
    ago = day.year - int(cover[2])
    return {"photos": [r[0] for r in rows], "years": sorted(years, reverse=True), "cover": cover[0], "lines": lines,
            "title": f"Il y a {ago} an{'s' if ago > 1 else ''}", "message": "\n".join(lines[:4]) + ("\n…" if len(lines) > 4 else "")}
