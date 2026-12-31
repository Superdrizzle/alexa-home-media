"""Signed stream HTTP view. The HMAC token is the only credential.

No directory listing, no unauthenticated browsing: a token authorises
exactly one file until it expires. Range requests are handled by
aiohttp's FileResponse, which the Alexa AudioPlayer requires.
"""

from __future__ import annotations

import logging
import mimetypes

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN, STREAM_PATH
from .tokens import TokenError, resolve_media_path, verify_token

_LOGGER = logging.getLogger(__name__)


class AlexaHomeMediaStreamView(HomeAssistantView):
    url = STREAM_PATH + "/{token}/{filename}"
    name = "api:alexa_home_media:stream"
    requires_auth = False  # Amazon fetches this; the signed token is the auth

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, token: str, filename: str) -> web.StreamResponse:
        managers = list(self.hass.data.get(DOMAIN, {}).get("managers", {}).values())
        if not managers:
            raise web.HTTPNotFound()
        manager = managers[0]
        try:
            relative_path = verify_token(token, manager.secret)
            path = resolve_media_path(manager.media_folder, relative_path)
        except TokenError as err:
            _LOGGER.warning("Rejected stream request: %s", err)
            raise web.HTTPForbidden() from err
        if not path.is_file():
            raise web.HTTPNotFound()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return web.FileResponse(
            path,
            headers={
                "Content-Type": content_type,
                "Cache-Control": "private, no-store",
                "Accept-Ranges": "bytes",
            },
        )
