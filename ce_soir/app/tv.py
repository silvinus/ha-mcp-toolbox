"""Opens a streaming app on an Android TV through Home Assistant. The apps ignore the title asked for, so only the app is opened."""
import asyncio
import os

import aiohttp

API_URL = os.environ.get("API_URL", "http://supervisor/core/api")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
LINKS = {"Netflix": "https://www.netflix.com/title", "Prime Video": "https://app.primevideo.com",
         "Disney+": "https://www.disneyplus.com", "HBO Max": "https://play.hbomax.com"}


class TvError(Exception):
    """Its text is shown to the user."""


class Tv:
    def __init__(self, entity):
        self.entity, self.session = (entity or "").strip(), None

    async def ask(self, method, path, body=None):
        try:
            async with self.session.request(method, API_URL + path, json=body, headers={"Authorization": "Bearer " + TOKEN},
                                            timeout=aiohttp.ClientTimeout(total=15)) as answer:
                if answer.status != 200:
                    raise TvError("Home Assistant n'a pas pu joindre la TV.")
                return await answer.json()
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise TvError("Home Assistant n'a pas pu joindre la TV.") from None

    async def state(self):
        return (await self.ask("GET", "/states/" + self.entity))["state"]

    async def open(self, platform, tries=15):
        link = LINKS[platform]
        if not self.entity:
            raise TvError("Aucune TV n'est choisie dans la configuration de l'app.")
        if await self.state() == "unavailable":
            raise TvError("La TV ne répond pas : vérifie qu'elle est branchée.")
        if await self.state() != "on":
            await self.ask("POST", "/services/remote/turn_on", {"entity_id": self.entity})
            for _ in range(tries):
                await asyncio.sleep(1)
                if await self.state() == "on":
                    break
            else:
                raise TvError("La TV ne s'allume pas.")
            await asyncio.sleep(3)  # it says "on" before it accepts an app
        await self.ask("POST", "/services/remote/turn_on", {"entity_id": self.entity, "activity": link})
