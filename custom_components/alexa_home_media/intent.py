"""Home Assistant Assist intent handlers.

Sentence definitions live in custom_sentences/en/alexa_home_media.yaml
(copy to <config>/custom_sentences/en/). These handlers receive the
slots those sentences capture.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


def _manager(hass: HomeAssistant):
    managers = list(hass.data.get(DOMAIN, {}).get("managers", {}).values())
    if not managers:
        raise HomeAssistantError("Alexa Home Media is not configured")
    return managers[0]


def _slot(intent_obj, name: str) -> str | None:
    slots = getattr(intent_obj, "slots", {}) or {}
    value = slots.get(name)
    if isinstance(value, dict):
        value = value.get("value")
    return str(value) if value else None


class _BaseHandler(intent.IntentHandler):
    async def _run(self, intent_obj, coro, success: str):
        response = intent_obj.create_response()
        try:
            await coro
        except HomeAssistantError as err:
            response.async_set_speech(str(err))
            return response
        response.async_set_speech(success)
        return response


class PlayIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaPlay"

    async def async_handle(self, intent_obj):
        manager = _manager(intent_obj.hass)
        title = _slot(intent_obj, "title") or ""
        room = _slot(intent_obj, "room")
        return await self._run(
            intent_obj,
            manager.async_play_by_name(title, room=room),
            f"Playing {title}" + (f" in the {room}" if room else ""),
        )


class TransportIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaTransport"

    async def async_handle(self, intent_obj):
        manager = _manager(intent_obj.hass)
        action = (_slot(intent_obj, "action") or "pause").lower().replace(" ", "_")
        room = _slot(intent_obj, "room")
        target = manager.resolve_target(room=room)
        return await self._run(
            intent_obj,
            manager.async_transport(target, action),
            f"{action.replace('_', ' ').title()} in the {manager.room_for_entity(target)}",
        )


class AnnounceIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaAnnounce"

    async def async_handle(self, intent_obj):
        manager = _manager(intent_obj.hass)
        message = _slot(intent_obj, "message") or ""
        room = _slot(intent_obj, "room")
        target = manager.resolve_target(room=room)
        return await self._run(
            intent_obj,
            manager.async_announce(target, message),
            "Announced",
        )


def async_register_intents(hass: HomeAssistant) -> None:
    for handler in (PlayIntentHandler(), TransportIntentHandler(), AnnounceIntentHandler()):
        intent.async_register(hass, handler)
