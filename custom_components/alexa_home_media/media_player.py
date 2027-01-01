"""Wrapper media_player per Echo: delegates to alexa_media, adds local browse."""

from __future__ import annotations

import logging
from urllib.parse import unquote

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaType,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN, SIGNAL_INDEX_UPDATED
from .index import MediaItem
from .manager import AlexaHomeMediaManager

_LOGGER = logging.getLogger(__name__)

FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: AlexaHomeMediaManager = hass.data[DOMAIN]["managers"][entry.entry_id]
    async_add_entities(
        AlexaHomeMediaPlayer(manager, entity_id) for entity_id in manager.entities
    )


class AlexaHomeMediaPlayer(MediaPlayerEntity):
    _attr_has_entity_name = True
    _attr_supported_features = FEATURES
    _attr_media_content_type = MediaType.MUSIC

    def __init__(self, manager: AlexaHomeMediaManager, underlying: str) -> None:
        self._manager = manager
        self._underlying = underlying
        self._attr_unique_id = f"{manager.entry.entry_id}_{underlying}"
        # With has_entity_name=True HA prefixes the device name, so the
        # entity name must be just "Home Media" (not "<room> Home Media").
        self._attr_name = "Home Media"
        room_name = manager.room_for_entity(underlying).strip().title()
        self._attr_device_info = {
            "identifiers": {(DOMAIN, underlying)},
            "name": room_name,
            "manufacturer": "Amazon (via Alexa)",
            "model": "Echo",
        }

    async def async_added_to_hass(self) -> None:
        @callback
        def _state_changed(_event) -> None:
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._underlying], _state_changed)
        )

        @callback
        def _index_updated(entry_id: str) -> None:
            if entry_id == self._manager.entry.entry_id:
                self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_INDEX_UPDATED, _index_updated)
        )

    # -- delegated state -----------------------------------------------------
    @property
    def _state(self):
        return self.hass.states.get(self._underlying)

    @property
    def available(self) -> bool:
        state = self._state
        return state is not None and state.state not in {"unavailable", "unknown"}

    @property
    def state(self):
        state = self._state
        return state.state if state else None

    @property
    def volume_level(self):
        state = self._state
        return state.attributes.get("volume_level") if state else None

    @property
    def is_volume_muted(self):
        state = self._state
        return state.attributes.get("is_volume_muted") if state else None

    @property
    def media_title(self):
        state = self._state
        return state.attributes.get("media_title") if state else None

    @property
    def media_artist(self):
        state = self._state
        return state.attributes.get("media_artist") if state else None

    @property
    def media_album_name(self):
        state = self._state
        return state.attributes.get("media_album_name") if state else None

    @property
    def media_duration(self):
        state = self._state
        return state.attributes.get("media_duration") if state else None

    @property
    def media_position(self):
        state = self._state
        return state.attributes.get("media_position") if state else None

    @property
    def media_image_url(self):
        state = self._state
        return state.attributes.get("entity_picture") if state else None

    @property
    def extra_state_attributes(self):
        return {
            "underlying_entity": self._underlying,
            "room": self._manager.room_for_entity(self._underlying),
            "indexed_tracks": len(self._manager.index.items),
            "index_ready": self._manager.index_ready,
            "indexing": self._manager.indexing,
            "index_error": self._manager.index_error,
        }

    # -- delegated control -----------------------------------------------------
    async def _call(self, service: str, data: dict | None = None) -> None:
        await self.hass.services.async_call(
            "media_player", service, data or {},
            target={"entity_id": self._underlying}, blocking=True,
        )

    async def async_media_play(self) -> None:
        await self._call("media_play")

    async def async_media_pause(self) -> None:
        await self._manager.async_transport(self._underlying, "pause")

    async def async_media_stop(self) -> None:
        await self._manager.async_transport(self._underlying, "stop")

    async def async_media_next_track(self) -> None:
        await self._manager.async_transport(self._underlying, "next")

    async def async_media_previous_track(self) -> None:
        await self._call("media_previous_track")

    async def async_set_volume_level(self, volume: float) -> None:
        await self._call("volume_set", {"volume_level": volume})

    async def async_volume_up(self) -> None:
        await self._call("volume_up")

    async def async_volume_down(self) -> None:
        await self._call("volume_down")

    async def async_mute_volume(self, mute: bool) -> None:
        await self._call("volume_mute", {"is_volume_muted": mute})

    async def async_turn_on(self) -> None:
        await self._call("turn_on")

    async def async_turn_off(self) -> None:
        await self._call("turn_off")

    # -- browse + play ---------------------------------------------------------
    def _track_node(self, item: MediaItem) -> BrowseMedia:
        return BrowseMedia(
            media_class=MediaClass.TRACK,
            media_content_id=f"track:{item.relative_path}",
            media_content_type=MediaType.MUSIC,
            title=f"{item.artist} - {item.title}" if item.artist else item.title,
            can_play=True,
            can_expand=False,
        )

    def _folder_node(self, folder: str, title: str) -> BrowseMedia:
        children = [self._track_node(i) for i in self._manager.index.items_in_folder(folder)]
        # Sub-folders one level down from this folder.
        prefix = f"{folder}/" if folder else ""
        subfolders = sorted({
            f[len(prefix):].split("/", 1)[0]
            for f in self._manager.index.folders()
            if f.startswith(prefix) and f != folder
        })
        children = [
            BrowseMedia(
                media_class=MediaClass.DIRECTORY,
                media_content_id=f"folder:{prefix}{name}",
                media_content_type=MediaType.MUSIC,
                title=name,
                can_play=False,
                can_expand=True,
            )
            for name in subfolders
        ] + children
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=f"folder:{folder}",
            media_content_type=MediaType.MUSIC,
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
        )

    async def async_browse_media(self, media_content_type=None, media_content_id=None) -> BrowseMedia:
        index = self._manager.index
        content_id = media_content_id or "root"
        if content_id == "root":
            children = [
                BrowseMedia(
                    media_class=MediaClass.DIRECTORY, media_content_id="all",
                    media_content_type=MediaType.MUSIC, title="All tracks",
                    can_play=False, can_expand=True,
                ),
                BrowseMedia(
                    media_class=MediaClass.PLAYLIST, media_content_id="playlists",
                    media_content_type=MediaType.PLAYLIST, title="Playlists",
                    can_play=False, can_expand=True,
                ),
                self._folder_node("", "Folders"),
            ]
            return BrowseMedia(
                media_class=MediaClass.DIRECTORY, media_content_id="root",
                media_content_type=MediaType.MUSIC, title="Alexa Home Media",
                can_play=False, can_expand=True, children=children,
            )
        if content_id == "all":
            return BrowseMedia(
                media_class=MediaClass.DIRECTORY, media_content_id="all",
                media_content_type=MediaType.MUSIC, title="All tracks",
                can_play=False, can_expand=True,
                children=[self._track_node(i) for i in index.items],
            )
        if content_id == "playlists":
            return BrowseMedia(
                media_class=MediaClass.PLAYLIST, media_content_id="playlists",
                media_content_type=MediaType.PLAYLIST, title="Playlists",
                can_play=False, can_expand=True,
                children=[
                    BrowseMedia(
                        media_class=MediaClass.PLAYLIST,
                        media_content_id=f"playlist:{p.relative_path}",
                        media_content_type=MediaType.PLAYLIST, title=p.title,
                        can_play=True, can_expand=True,
                    )
                    for p in index.playlists
                ],
            )
        if content_id.startswith("folder:"):
            folder = content_id.removeprefix("folder:")
            return self._folder_node(folder, folder.rsplit("/", 1)[-1] or "Folders")
        if content_id.startswith("playlist:"):
            relative = content_id.removeprefix("playlist:")
            playlist = next((p for p in index.playlists if p.relative_path == relative), None)
            if playlist is None:
                raise HomeAssistantError(f"Unknown playlist: {relative}")
            return BrowseMedia(
                media_class=MediaClass.PLAYLIST, media_content_id=content_id,
                media_content_type=MediaType.PLAYLIST, title=playlist.title,
                can_play=True, can_expand=True,
                children=[self._track_node(i) for i in index.playlist_items(playlist)],
            )
        raise HomeAssistantError(f"Cannot browse: {content_id}")

    async def async_play_media(self, media_type: str, media_id: str, **kwargs) -> None:
        manager = self._manager
        # Route Alexa-specific media types through the manager so they work
        # with both Alexa Media Player and the official Alexa Devices integration.
        if media_type == "custom":
            await manager.async_custom_command(self._underlying, media_id)
            return
        if media_type in {"announce", "tts"}:
            await manager.async_announce(
                self._underlying, media_id, announce=media_type == "announce"
            )
            return
        if media_id.startswith("track:"):
            item = manager.index.get(media_id.removeprefix("track:"))
            if item is None:
                raise HomeAssistantError(f"Unknown track: {media_id}")
            await manager.async_play_item(self._underlying, item)
            return
        if media_id.startswith("playlist:"):
            relative = media_id.removeprefix("playlist:")
            playlist = next((p for p in manager.index.playlists if p.relative_path == relative), None)
            if playlist is None:
                raise HomeAssistantError(f"Unknown playlist: {relative}")
            await manager.async_play_items(self._underlying, manager.index.playlist_items(playlist))
            return
        if media_id.startswith("media-source://"):
            # media-source://media_source/local/<path> (HA local media)
            path = unquote(media_id.removeprefix("media-source://media_source/"))
            if path.startswith("local/"):
                path = path.removeprefix("local/")
            item = manager.index.get(path)
            if item is None:
                raise HomeAssistantError(
                    f"{path} is not in the Alexa Home Media index ({manager.media_folder}). "
                    "Point the media folder at your HA media directory and refresh the index."
                )
            await manager.async_play_item(self._underlying, item)
            return
        if media_id.startswith(("http://", "https://")):
            await manager.async_play_url(self._underlying, media_id)
            return
        # Bare local path or a title to fuzzy-match.
        item = manager.index.get(media_id) or manager.index.best_match(media_id)
        if item is None:
            raise HomeAssistantError(f"No local media matches: {media_id}")
        await manager.async_play_item(self._underlying, item)
