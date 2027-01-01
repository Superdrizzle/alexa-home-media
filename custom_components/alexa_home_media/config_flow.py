"""Config flow: pick existing Alexa Devices/Media Echo entities + media folder."""

from __future__ import annotations

import os
import secrets

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .audio import validate_external_base_url
from .const import (
    ALEXA_PLATFORMS,
    CONF_ENTITIES,
    CONF_EXTERNAL_BASE_URL,
    CONF_MEDIA_FOLDER,
    CONF_ROOM_NAMES,
    CONF_SECRET,
    DEFAULT_MEDIA_FOLDER,
    DOMAIN,
)


def _alexa_media_entities(hass) -> list[str]:
    """media_player entities created by Alexa Media Player or Alexa Devices."""
    registry = er.async_get(hass)
    found = [
        entry.entity_id
        for entry in registry.entities.values()
        if entry.domain == "media_player" and entry.platform in ALEXA_PLATFORMS
    ]
    if found:
        return sorted(found)
    # Fallback for unusual registry setups: any media_player whose object_id
    # looks like an Echo, excluding our own wrapper entities.
    return sorted(
        state.entity_id
        for state in hass.states.async_all("media_player")
        if "echo" in state.entity_id
        and not state.entity_id.endswith("_home_media")
    )


def _schema(hass, defaults: dict) -> vol.Schema:
    entities = _alexa_media_entities(hass)
    entity_selector = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=entities or [defaults.get(CONF_ENTITIES, [])],
            multiple=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    ) if entities else selector.EntitySelector(
        selector.EntitySelectorConfig(domain="media_player", multiple=True)
    )
    return vol.Schema(
        {
            vol.Required(CONF_ENTITIES, default=defaults.get(CONF_ENTITIES, entities)): entity_selector,
            vol.Required(CONF_MEDIA_FOLDER, default=defaults.get(CONF_MEDIA_FOLDER, DEFAULT_MEDIA_FOLDER)): str,
            vol.Optional(CONF_EXTERNAL_BASE_URL, default=defaults.get(CONF_EXTERNAL_BASE_URL, "")): str,
            vol.Optional(CONF_ROOM_NAMES, default=defaults.get(CONF_ROOM_NAMES, "")): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        }
    )


def _validate(hass, user_input: dict) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not user_input.get(CONF_ENTITIES):
        errors[CONF_ENTITIES] = "no_entities"
    folder = user_input.get(CONF_MEDIA_FOLDER, "")
    if not os.path.isdir(folder):
        errors[CONF_MEDIA_FOLDER] = "folder_not_found"
    external = (user_input.get(CONF_EXTERNAL_BASE_URL) or "").strip()
    if external:
        ok, _ = validate_external_base_url(external)
        if not ok:
            errors[CONF_EXTERNAL_BASE_URL] = "external_url_invalid"
    return errors


class AlexaHomeMediaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None) -> FlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self.hass.async_add_executor_job(_validate, self.hass, user_input)
            if not errors:
                data = dict(user_input)
                data[CONF_SECRET] = secrets.token_hex(32)
                return self.async_create_entry(title="Alexa Home Media", data=data)
        if not _alexa_media_entities(self.hass):
            errors.setdefault("base", "alexa_media_missing")
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(self.hass, user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return AlexaHomeMediaOptionsFlow(config_entry)


class AlexaHomeMediaOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input=None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self.hass.async_add_executor_job(_validate, self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="", data=user_input)
        defaults = {**self._entry.data, **self._entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(self.hass, defaults),
            errors=errors,
        )
