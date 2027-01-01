"""Alexa Home Media: local media + voice control for Echo devices.

Companion to the official Alexa Devices integration or Alexa Media
Player (alexa_media), which owns the Amazon login and the Echo
media_player entities. This integration adds the local library,
browse/search, signed streaming and voice layer.
"""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    SERVICE_ANNOUNCE,
    SERVICE_PLAY_BY_NAME,
    SERVICE_PLAY_URL,
    SERVICE_REFRESH_INDEX,
    SERVICE_RESOLVE_BY_NAME,
    SERVICE_VOICE_COMMAND,
)
from .intent import async_register_intents
from .manager import AlexaHomeMediaManager
from .parser import parse_voice_command
from .views import AlexaHomeMediaStreamView

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.MEDIA_PLAYER]

_TARGET = {
    vol.Optional("entity_id"): cv.entity_id,
    vol.Optional("room"): cv.string,
}


def _manager(hass: HomeAssistant) -> AlexaHomeMediaManager:
    managers = list(hass.data.get(DOMAIN, {}).get("managers", {}).values())
    if not managers:
        raise HomeAssistantError("Alexa Home Media is not configured")
    return managers[0]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager = AlexaHomeMediaManager(hass, entry)

    domain_data = hass.data.setdefault(DOMAIN, {"managers": {}, "view_registered": False})
    domain_data["managers"][entry.entry_id] = manager
    if not domain_data["view_registered"]:
        hass.http.register_view(AlexaHomeMediaStreamView(hass))
        domain_data["view_registered"] = True
    async_register_intents(hass)
    _async_register_services(hass)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    # Never block startup on a full library scan (large CIFS/NFS libraries can
    # take minutes). Load the last cached index if present; otherwise index in
    # the background and refresh the cached copy.
    if not await manager.async_load_cache():
        manager.start_background_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        manager = hass.data.get(DOMAIN, {}).get("managers", {}).pop(entry.entry_id, None)
        if manager is not None:
            await manager.async_stop()
    return unloaded


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_PLAY_BY_NAME):
        return

    async def play_by_name(call: ServiceCall) -> dict:
        return await _manager(hass).async_play_by_name(
            call.data["name"],
            entity_id=call.data.get("entity_id"),
            room=call.data.get("room"),
            source=call.data.get("source"),
        )

    async def play_url(call: ServiceCall) -> dict:
        manager = _manager(hass)
        target = manager.resolve_target(call.data.get("entity_id"), call.data.get("room"))
        return await manager.async_play_url(target, call.data["url"], call.data.get("title"))

    async def announce(call: ServiceCall) -> None:
        manager = _manager(hass)
        target = manager.resolve_target(call.data.get("entity_id"), call.data.get("room"))
        await manager.async_announce(target, call.data["message"], call.data.get("announce", True))

    async def voice_command(call: ServiceCall) -> dict:
        manager = _manager(hass)
        command = parse_voice_command(call.data["text"])
        room = command.room or call.data.get("room")
        entity_id = call.data.get("entity_id")
        if command.action == "play" and command.title:
            return await manager.async_play_by_name(
                command.title, entity_id=entity_id, room=room, source=command.source
            )
        if command.action == "announce" and command.message:
            target = manager.resolve_target(entity_id, room)
            await manager.async_announce(target, command.message)
            return {"action": "announce", "entity_id": target}
        if command.action in {"pause", "stop", "resume", "next", "previous", "volume_up", "volume_down"}:
            target = manager.resolve_target(entity_id, room)
            await manager.async_transport(target, command.action)
            return {"action": command.action, "entity_id": target}
        raise HomeAssistantError(
            f"Could not parse voice command: {call.data['text']!r}. "
            "Try 'play <title> in <room>', 'pause in <room>', 'announce <message>'."
        )

    async def resolve_by_name(call: ServiceCall) -> dict:
        """Used by the Alexa skill Lambda: returns signed stream URL(s)."""
        return _manager(hass).resolve_for_skill(call.data["name"], room=call.data.get("room"))

    async def refresh_index(call: ServiceCall) -> dict:
        manager = _manager(hass)
        await manager.async_refresh_index()
        return {"tracks": len(manager.index.items), "playlists": len(manager.index.playlists)}

    hass.services.async_register(
        DOMAIN, SERVICE_PLAY_BY_NAME, play_by_name,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Optional("source"): cv.string, **_TARGET}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_PLAY_URL, play_url,
        schema=vol.Schema({vol.Required("url"): cv.url, vol.Optional("title"): cv.string, **_TARGET}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_ANNOUNCE, announce,
        schema=vol.Schema({
            vol.Required("message"): cv.string,
            vol.Optional("announce", default=True): cv.boolean,
            **_TARGET,
        }),
    )
    hass.services.async_register(
        DOMAIN, SERVICE_VOICE_COMMAND, voice_command,
        schema=vol.Schema({vol.Required("text"): cv.string, **_TARGET}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_RESOLVE_BY_NAME, resolve_by_name,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Optional("room"): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REFRESH_INDEX, refresh_index,
        schema=vol.Schema({}),
        supports_response=SupportsResponse.OPTIONAL,
    )
