"""Once a day, looks for titles of the "À voir" list that have just come to one of our subscriptions."""
import asyncio
import logging
import os
import time

import aiohttp

from picker import on
from tmdb import TmdbError

log = logging.getLogger("ce_soir")
API_URL = os.environ.get("API_URL", "http://supervisor/core/api")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
EVENT = "ce_soir_disponible"
HOUR = 18  # before the evening, never at night
AGAIN_S = 30 * 86400  # a title that blinks in TMDB's data is not announced twice


def due(checked, now):
    """From 18:00, once a day."""
    today = time.localtime(now)
    return today.tm_hour >= HOUR and time.localtime(checked)[:3] != today[:3]


def sentence(titles):
    if len(titles) == 1:
        return f"« {titles[0]['title']} » est maintenant sur {' et '.join(titles[0]['on'])}."
    return "Maintenant disponibles : " + ", ".join(f"« {t['title']} » ({', '.join(t['on'])})" for t in titles) + "."


async def check(tmdb, opinions, send, now):
    """Compares with what was known. A title is new when none of our subscriptions had it the time before."""
    seen, new = [], []
    for key, o in list(opinions.items()):
        if o["verdict"] != "later":
            continue
        kind, number = key.split(":")
        try:
            where = on(await tmdb.details(kind, number), await tmdb.providers(kind))
        except TmdbError:
            continue  # what was known stays, the next day compares again
        if opinions.get(key) is not o:
            continue  # changed on the page meanwhile
        seen.append((o, where))
        if where and o.get("on") == [] and now - o.get("told", 0) > AGAIN_S:
            new.append((o, {"key": key, "title": o["title"], "on": where, "poster": o["poster"]}))
    if new:
        titles = [t for _, t in new]
        await send({"message": sentence(titles), "count": len(titles), "titles": titles,
                    "image": next((f"https://image.tmdb.org/t/p/w500{t['poster']}" for t in titles if t["poster"]), "")})
        for o, _ in new:
            o["told"] = o["arrived"] = now
    for o, where in seen:  # only once the message has left
        o["on"] = where
    return len(seen), len(new)


async def send(session, data):
    async with session.post(f"{API_URL}/events/{EVENT}", json=data, headers={"Authorization": "Bearer " + TOKEN},
                            timeout=aiohttp.ClientTimeout(total=15)) as answer:
        answer.raise_for_status()


async def daily(app, session, every=600):
    while True:
        try:
            if app.tmdb.key and due(app.checked, time.time()):
                seen, new = await check(app.tmdb, app.opinions, lambda data: send(session, data), time.time())
                if seen or not any(o["verdict"] == "later" for o in app.opinions.values()):
                    app.checked = time.time()
                    app.save()
                    log.info("Liste « À voir » : %d titres contrôlés, %d nouveaux", seen, new)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            log.warning("Home Assistant n'a pas reçu l'annonce, nouvel essai dans dix minutes")
        except Exception:
            log.exception("Contrôle de la liste « À voir »")
        await asyncio.sleep(every)
