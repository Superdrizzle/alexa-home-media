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
from .parser import parse_voice_command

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


def _parsed_text(intent_obj) -> str:
    return getattr(intent_obj, "text_input", None) or ""


def _play_slots(intent_obj) -> tuple[str, str | None]:
    """Return (title, room), repairing the greedy wildcard slot match.

    Hassil ranks a wildcard match for a bare ``play {title}`` above the
    room-qualified sentence, so ``play Judith in the kitchen`` can arrive
    as title="Judith in the kitchen", room=None. Re-parse the original
    utterance when the room was swallowed by the wildcard.
    """
    title = _slot(intent_obj, "title") or ""
    room = _slot(intent_obj, "room")
    parsed = parse_voice_command(_parsed_text(intent_obj))
    if parsed.action == "play":
        if not room:
            room = parsed.room
        if parsed.title and (not title or room or title == parsed.title):
            title = parsed.title
    return title, room


def _announce_slots(intent_obj) -> tuple[str, str | None]:
    message = _slot(intent_obj, "message") or ""
    room = _slot(intent_obj, "room")
    parsed = parse_voice_command(_parsed_text(intent_obj))
    if parsed.action == "announce":
        if not room:
            room = parsed.room
        if parsed.message and (not message or room or message == parsed.message):
            message = parsed.message
    return message, room


def _transport_slots(intent_obj) -> tuple[str, str | None]:
    action = (_slot(intent_obj, "action") or "pause").lower().replace(" ", "_")
    room = _slot(intent_obj, "room")
    parsed = parse_voice_command(_parsed_text(intent_obj))
    if parsed.action not in {"unknown", "play", "announce"}:
        if not room:
            room = parsed.room
        if not _slot(intent_obj, "action"):
            action = parsed.action
    return action, room


class _BaseHandler(intent.IntentHandler):
    async def _run(self, intent_obj, action, success):
        """Run an async action and turn expected failures into speech."""
        response = intent_obj.create_response()
        try:
            result = await action()
        except HomeAssistantError as err:
            response.async_set_speech(str(err))
            return response
        except Exception:  # noqa: BLE001 - Assist must answer, not crash
            _LOGGER.exception("Unexpected error handling %s", self.intent_type)
            response.async_set_speech("Something went wrong handling that request.")
            return response
        response.async_set_speech(success(result) if callable(success) else success)
        return response


class PlayIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaPlay"

    async def async_handle(self, intent_obj):
        title, room = _play_slots(intent_obj)

        async def _play():
            manager = _manager(intent_obj.hass)
            return await manager.async_play_by_name(title, room=room)

        return await self._run(
            intent_obj,
            _play,
            f"Playing {title}" + (f" in the {room}" if room else ""),
        )


class TransportIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaTransport"

    async def async_handle(self, intent_obj):
        action, room = _transport_slots(intent_obj)

        async def _transport():
            manager = _manager(intent_obj.hass)
            target = manager.resolve_target(room=room)
            await manager.async_transport(target, action)
            return manager.room_for_entity(target)

        return await self._run(
            intent_obj,
            _transport,
            lambda where: f"{action.replace('_', ' ').title()} in the {where}",
        )


class AnnounceIntentHandler(_BaseHandler):
    intent_type = "AlexaHomeMediaAnnounce"

    async def async_handle(self, intent_obj):
        message, room = _announce_slots(intent_obj)

        async def _announce():
            manager = _manager(intent_obj.hass)
            target = manager.resolve_target(room=room)
            await manager.async_announce(target, message)
            return target

        return await self._run(intent_obj, _announce, "Announced")


def async_register_intents(hass: HomeAssistant) -> None:
    existing = {handler.intent_type for handler in intent.async_get(hass)}
    for handler in (PlayIntentHandler(), TransportIntentHandler(), AnnounceIntentHandler()):
        if handler.intent_type in existing:
            continue
        intent.async_register(hass, handler)


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Intent platform entry point used by HA 2024.4+ discovery."""
    async_register_intents(hass)
