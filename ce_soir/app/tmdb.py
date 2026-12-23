"""The few questions this app asks to TMDB. The key never appears in an error or in the log."""
import asyncio
import os
import re
import time

import aiohttp

API = os.environ.get("TMDB_API", "https://api.themoviedb.org/3")
KEEP_S = 6 * 3600

PLATFORMS = {  # option: (label, names used by TMDB, its variants with ads or sold through another shop included)
    "netflix": ("Netflix", re.compile(r"^netflix\b", re.I)),
    "prime_video": ("Prime Video", re.compile(r"^(amazon )?prime video\b", re.I)),
    "disney": ("Disney+", re.compile(r"^disney ?(plus\b|\+)", re.I)),
    "hbo_max": ("HBO Max", re.compile(r"^(hbo )?max\b", re.I)),
}


class TmdbError(Exception):
    """Its text is shown to the user."""


class Tmdb:
    def __init__(self, key, wanted):
        self.key, self.wanted = (key or "").strip(), wanted
        self.session, self.cache = None, {}
        self.slots = asyncio.Semaphore(8)

    async def get(self, path, **params):
        if not self.key:
            raise TmdbError("cle")
        mark = (path, tuple(sorted(params.items())))
        found = self.cache.get(mark)
        if found and time.time() - found[0] < KEEP_S:
            return found[1]
        headers = {"Accept": "application/json"}
        sent = {k: str(v) for k, v in params.items()}
        if self.key.startswith("eyJ"):
            headers["Authorization"] = "Bearer " + self.key
        else:
            sent["api_key"] = self.key
        async with self.slots:
            for attempt in (1, 2):
                try:
                    async with self.session.get(API + path, params=sent, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as answer:
                        if answer.status == 429 and attempt == 1:
                            await asyncio.sleep(2)
                            continue
                        if answer.status == 401:
                            raise TmdbError("cle_refusee")
                        if answer.status != 200:
                            raise TmdbError(f"TMDB a répondu {answer.status}, réessaie dans un moment.")
                        data = await answer.json()
                        break
                except (aiohttp.ClientError, asyncio.TimeoutError):  # their text holds the address, hence the key
                    raise TmdbError("TMDB ne répond pas, réessaie dans un moment.") from None
        if len(self.cache) > 2000:
            self.cache.clear()
        self.cache[mark] = (time.time(), data)
        return data

    async def providers(self, kind):
        """TMDB's number: our name, for the subscriptions we have in France."""
        rows = (await self.get(f"/watch/providers/{kind}", language="fr-FR", watch_region="FR"))["results"]
        known = [PLATFORMS[name] for name in PLATFORMS if self.wanted.get(name)]
        found = {r["provider_id"]: label for r in rows for label, names in known if names.search(r["provider_name"])}
        if not found:
            raise TmdbError("Aucun abonnement choisi, ou TMDB ne les reconnaît plus.")
        return found

    async def details(self, kind, number):
        ratings = "release_dates" if kind == "movie" else "content_ratings"
        return await self.get(f"/{kind}/{number}", language="fr-FR", append_to_response="watch/providers," + ratings)
