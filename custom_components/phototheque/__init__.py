"""Photothèque: the sorted photos of the app, in the Media panel."""

from __future__ import annotations

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, ROOT
from .library import Library


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the pictures; the folders are in media_source.py."""
    if DOMAIN not in hass.data:  # views cannot be removed, so they are registered once
        hass.data[DOMAIN] = Library(ROOT)
        hass.http.register_view(PictureView(hass))
        hass.http.register_view(FaceView(hass))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload; the media source refuses to answer without a loaded entry."""
    return True


class PictureView(HomeAssistantView):
    """A photo, for a signed-in user or through a link signed by Home Assistant."""

    url = "/api/phototheque/{kind}/{sha1}.jpg"
    name = "api:phototheque:picture"

    def __init__(self, hass: HomeAssistant) -> None:
        """Keep the library at hand."""
        self.hass = hass

    async def get(self, request: web.Request, kind: str, sha1: str) -> web.StreamResponse:
        """Send the file."""
        file = await self.hass.async_add_executor_job(self.hass.data[DOMAIN].picture, kind, sha1)
        if file is None:
            raise web.HTTPNotFound
        return web.FileResponse(file, headers={"Cache-Control": "private, max-age=86400", "Content-Type": "image/jpeg"})


class FaceView(HomeAssistantView):
    """The face shown on the folder of a person."""

    url = "/api/phototheque/face/{ident:[0-9]+}"
    name = "api:phototheque:face"

    def __init__(self, hass: HomeAssistant) -> None:
        """Keep the library at hand."""
        self.hass = hass

    async def get(self, request: web.Request, ident: str) -> web.Response:
        """Send the picture."""
        body = await self.hass.async_add_executor_job(self.hass.data[DOMAIN].face, int(ident))
        if not body:
            raise web.HTTPNotFound
        return web.Response(body=body, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
