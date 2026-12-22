"""Folders of the Photothèque in the Media panel."""

from __future__ import annotations

from homeassistant.components.media_player import BrowseError, MediaClass
from homeassistant.components.media_source import BrowseMediaSource, MediaSource, MediaSourceItem, PlayMedia, Unresolvable
from homeassistant.components.websocket_api import current_connection
from homeassistant.core import HomeAssistant

from .const import CONF_EVERYONE, DOMAIN
from .library import LibraryError, Node


async def async_get_media_source(hass: HomeAssistant) -> PhotothequeSource:
    """Set up the media source."""
    return PhotothequeSource(hass)


class PhotothequeSource(MediaSource):
    """Memories, people, albums, dates and places."""

    name = "Photothèque"

    def __init__(self, hass: HomeAssistant) -> None:
        """Keep Home Assistant at hand."""
        super().__init__(DOMAIN)
        self.hass = hass

    def _refusal(self) -> str | None:
        """Why the current user cannot see the photos, if so. Automations have no connection and are allowed."""
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return "La photothèque est désactivée."
        connection = current_connection.get()
        if connection and not connection.user.is_admin and not entries[0].options.get(CONF_EVERYONE, False):
            return "La photothèque est réservée aux administrateurs."
        return None

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Give the address of a photo; Home Assistant signs it."""
        if refusal := self._refusal():
            raise Unresolvable(refusal)
        kind, _, sha1 = item.identifier.partition("/")
        file = kind == "photo" and await self.hass.async_add_executor_job(self.hass.data[DOMAIN].picture, "view", sha1)
        if not file:
            raise Unresolvable("Cette photo n'est pas sur le Pi.")
        return PlayMedia(f"/api/phototheque/view/{sha1}.jpg", "image/jpeg", path=file)

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """List a folder."""
        if refusal := self._refusal():
            raise BrowseError(refusal)
        try:
            node = await self.hass.async_add_executor_job(self.hass.data[DOMAIN].browse, item.identifier)
        except LibraryError as error:
            raise BrowseError(str(error)) from error
        media = self._media(node)
        media.children = [self._media(child) for child in node.children]
        media.children_media_class = MediaClass.IMAGE if node.children and node.children[0].photo else MediaClass.DIRECTORY
        return media

    @staticmethod
    def _media(node: Node) -> BrowseMediaSource:
        thumbnail = None
        if node.face is not None:
            thumbnail = f"/api/phototheque/face/{node.face}"
        elif picture := node.photo or node.cover:
            thumbnail = f"/api/phototheque/thumb/{picture}.jpg"
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=node.key or None,
            media_class=MediaClass.IMAGE if node.photo else MediaClass.DIRECTORY,
            media_content_type="image/jpeg" if node.photo else "",
            title=node.title,
            thumbnail=thumbnail,
            can_play=node.photo is not None,
            can_expand=node.photo is None,
        )
