"""The Google Photos album shown by the photo frame. Each month its photos are replaced.

The app only asks Google for the right to add photos and to change what it added itself: it cannot see the other photos of the account.
Google gives applications no way to delete a photo: the old ones leave the album but stay in the account until someone deletes them.
"""
import asyncio
import base64
import hashlib
import json
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import aiohttp

NAME = "Cadre photo"
SCOPES = "https://www.googleapis.com/auth/photoslibrary.appendonly https://www.googleapis.com/auth/photoslibrary.edit.appcreateddata"
BACK = "http://127.0.0.1:53682/"  # nothing listens there: the address that the browser fails to open holds the code
ASK, ACCOUNTS, PHOTOS = "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com", "https://photoslibrary.googleapis.com/v1"
AT_ONCE = 50  # what Google accepts in one request


class AlbumError(Exception):
    """The message is shown to the user."""


class Album:
    def __init__(self, folder, identity, secret, accounts=ACCOUNTS, photos=PHOTOS):
        self.file, self.identity, self.secret, self.accounts, self.photos = folder / "album.json", identity, secret, accounts, photos
        self.saved = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}
        self.asking, self.access, self.until, self.lock = None, None, 0, asyncio.Lock()

    @property
    def configured(self):
        return bool(self.identity and self.secret)

    @property
    def linked(self):
        return self.configured and bool(self.saved.get("refresh"))

    def save(self, **more):
        self.saved.update(more)
        partial = self.file.with_suffix(".partial")
        partial.touch(mode=0o600)
        partial.write_text(json.dumps(self.saved), encoding="utf-8")
        partial.replace(self.file)

    def ask(self):
        """The page of Google where the owner agrees."""
        if not self.configured:
            raise AlbumError("Il manque l'identifiant et le code secret Google dans la configuration de l'app.")
        self.asking = {"state": secrets.token_urlsafe(24), "proof": secrets.token_urlsafe(48)}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.asking["proof"].encode()).digest()).rstrip(b"=").decode()
        return ASK + "?" + urlencode({"client_id": self.identity, "redirect_uri": BACK, "response_type": "code", "scope": SCOPES, "state": self.asking["state"],
                                      "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})

    async def answer(self, http, address):
        """`address`: where the browser ended up after the agreement."""
        given = {k: v[0] for k, v in parse_qs(urlsplit(address.strip()).query).items()}
        if not self.asking or not secrets.compare_digest(given.get("state", "").encode(), self.asking["state"].encode()):
            raise AlbumError("Cette adresse ne correspond pas à la demande en cours : recommence depuis « Relier Google Photos ».")
        if not given.get("code"):
            raise AlbumError("Google n'a pas donné son accord.")
        asking, self.asking = self.asking, None
        found = await self.token(http, grant_type="authorization_code", code=given["code"], code_verifier=asking["proof"], redirect_uri=BACK)
        if not found.get("refresh_token") or not set(SCOPES.split()) <= set(found.get("scope", "").split()):
            raise AlbumError("Il manque une autorisation : recommence et coche les deux cases.")
        self.save(refresh=found["refresh_token"])

    async def token(self, http, **form):
        try:
            async with http.post(self.accounts + "/token", data={"client_id": self.identity, "client_secret": self.secret, **form}, timeout=aiohttp.ClientTimeout(total=30)) as r:
                found = await r.json(content_type=None)
                if r.status == 200:
                    self.access, self.until = found["access_token"], time.time() + found.get("expires_in", 3600) - 120
                    return found
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise AlbumError("Google ne répond pas.") from error
        reason = found.get("error") if isinstance(found, dict) else None
        if reason == "invalid_grant" and "refresh_token" in form:
            self.save(refresh=None)
            raise AlbumError("L'accord avec Google a expiré : relie Google Photos à nouveau.")
        raise AlbumError(f"Google a refusé la connexion ({reason or r.status}).")

    async def call(self, http, path, body, **headers):
        """(status, answer)"""
        if not self.access or time.time() > self.until:
            await self.token(http, grant_type="refresh_token", refresh_token=self.saved["refresh"])
        sent = {"data": body} if isinstance(body, bytes) else {"json": body}
        try:
            async with http.post(self.photos + path, headers={"Authorization": f"Bearer {self.access}", **headers}, timeout=aiohttp.ClientTimeout(total=90), **sent) as r:
                text = await r.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise AlbumError("Google Photos ne répond pas.") from error
        if r.status == 401:
            self.access = None
        try:
            return r.status, json.loads(text)
        except ValueError:
            return r.status, text

    async def replace(self, http, month, photos, read):
        """Adds the photos, then takes the older ones out: the album is never empty. `read(sha1)` gives the picture. Can be started again after a failure."""
        async with self.lock:
            if not self.linked:
                raise AlbumError("Google Photos n'est pas relié.")
            if not self.saved.get("album"):
                status, made = await self.call(http, "/albums", {"album": {"title": NAME}})
                if status != 200:
                    raise AlbumError(said("Album non créé", status, made))
                self.save(album=made["id"], address=made.get("productUrl"), items={})
            items, tokens = dict(self.saved["items"]), []
            for sha1 in photos:
                picture = None if sha1 in items else await asyncio.to_thread(read, sha1)
                if not picture:
                    continue
                status, token = await self.call(http, "/uploads", picture, **{
                    "Content-Type": "application/octet-stream", "X-Goog-Upload-Content-Type": "image/jpeg", "X-Goog-Upload-Protocol": "raw"})
                if status != 200:
                    raise AlbumError(said("Photo non envoyée", status, token))
                tokens.append((sha1, str(token)))
            for at in range(0, len(tokens), AT_ONCE):
                some = tokens[at:at + AT_ONCE]
                status, made = await self.call(http, "/mediaItems:batchCreate", {"albumId": self.saved["album"], "newMediaItems": [
                    {"simpleMediaItem": {"fileName": f"cadre-{month}-{sha1[:8]}.jpg", "uploadToken": token}} for sha1, token in some]})
                if status == 404:
                    self.save(album=None, items={})
                    raise AlbumError("L'album a disparu de Google Photos : un nouveau sera créé au prochain essai, à choisir sur le Nest.")
                if status not in (200, 207):
                    raise AlbumError(said("Photos non ajoutées", status, made))
                by_token = {r.get("uploadToken"): r["mediaItem"]["id"] for r in made.get("newMediaItemResults", []) if r.get("mediaItem")}
                items.update({sha1: by_token[token] for sha1, token in some if token in by_token})
                self.save(items=items)
            there = [s for s in photos if s in items]
            if not there:
                raise AlbumError("Aucune photo n'a pu être envoyée : l'album n'a pas changé.")
            removed = await self.remove(http, [s for s in items if s not in there])
            self.save(month=month, sent_at=time.time())
            return {"month": month, "count": len(there), "added": len(tokens), "removed": removed}

    async def remove(self, http, old):
        path, items, count = f"/albums/{self.saved['album']}:batchRemoveMediaItems", dict(self.saved["items"]), 0
        for at in range(0, len(old), AT_ONCE):
            some = old[at:at + AT_ONCE]
            status, _ = await self.call(http, path, {"mediaItemIds": [items[s] for s in some]})
            for sha1 in some:
                alone = status
                if status != 200:  # one photo already deleted by hand makes Google refuse them all
                    alone, _ = await self.call(http, path, {"mediaItemIds": [items[sha1]]})
                if alone in (200, 400, 404):
                    items.pop(sha1)
                    count += 1
            self.save(items=items)
        if any(s in items for s in old):
            raise AlbumError("Les nouvelles photos sont là, mais les anciennes n'ont pas pu être retirées de l'album.")
        return count


def said(what, status, answer):
    error = answer.get("error") if isinstance(answer, dict) else None
    return f"{what} : {str(error.get('message', status))[:160] if isinstance(error, dict) else status}"
