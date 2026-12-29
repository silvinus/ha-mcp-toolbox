"""The best photos of a month for a photo frame, chosen on the Pi: the PC gave each photo its mark when it sorted it, and may be off.

The PC leaves out the papers, the near copies and what looks private; such a photo has no mark and can never be chosen here.
"""
import io
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from PIL import Image

COUNT, FEWEST, SIZE = 30, 10, 1280  # the screen of a Nest Hub is 1024 x 600
FAVORITE = 0.25  # a heart counts more than the look
CROWD = 0.25  # what a day loses when it already has more than its share
MONTH = re.compile(r"20\d\d-(0[1-9]|1[0-2])")


class FrameError(ValueError):
    """The message is shown to the user."""


def choose(file, month, favorites=(), hidden=(), count=COUNT):
    """The SHA-1 of the photos, from the first to the last of the month."""
    if not MONTH.fullmatch(month):
        raise FrameError("Mois invalide.")
    if not Path(file).exists():
        raise FrameError("Aucune photo triée pour l'instant.")
    with closing(sqlite3.connect(f"file:{Path(file).as_posix()}?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='frame'").fetchone():
            raise FrameError("Le PC n'a pas encore noté les photos : allume-le quelques minutes.")
        left = {sha1: (taken, score + FAVORITE * (sha1 in favorites)) for sha1, taken, score in db.execute(
            "SELECT frame.sha1, MIN(taken_at), score FROM frame JOIN photos ON photos.sha1=frame.sha1 WHERE sure=1 AND dark=0 AND substr(taken_at, 1, 7)=? GROUP BY frame.sha1", (month,))
            if sha1 not in hidden}
    count = min(count, max(FEWEST, len(left) // 2))  # a quiet month gives fewer photos, not worse ones
    days = {}
    for taken, _ in left.values():
        days[taken[:10]] = days.get(taken[:10], 0) + 1
    total, chosen, present = sum(math.sqrt(n) for n in days.values()) or 1, {}, {}

    def value(sha1):
        taken, score = left[sha1]
        share = max(count * math.sqrt(days[taken[:10]]) / total, 1)
        return score - CROWD * (present.get(taken[:10], 0) + 1) / share, sha1
    while left and len(chosen) < count:
        best = max(left, key=value)
        taken = left.pop(best)[0]
        chosen[best] = taken
        present[taken[:10]] = present.get(taken[:10], 0) + 1
    return sorted(chosen, key=lambda s: (chosen[s], s))


def reduced(views, sha1):
    """The bytes of a reduced picture, without any detail of the original file (place, date, camera). None when the picture never came."""
    source = Path(views) / sha1[:2] / f"{sha1}.jpg"
    if not source.exists():
        return None
    with Image.open(source) as image:
        image.draft("RGB", (SIZE, SIZE))
        small = image.convert("RGB")
    small.thumbnail((SIZE, SIZE), Image.LANCZOS)
    small.info.clear()
    out = io.BytesIO()
    small.save(out, "JPEG", quality=84, progressive=True)
    return out.getvalue()


def before(today):
    """The month that ended last."""
    return f"{today.year - (today.month == 1)}-{(today.month - 2) % 12 + 1:02}"
