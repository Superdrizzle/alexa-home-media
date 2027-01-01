"""Runtime manager: index, target resolution and playback routing."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from urllib.parse import quote

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.network import get_url

from .audio import build_ssml_audio, ssml_eligibility, validate_external_base_url
from .const import (
    CONF_ENTITIES,
    CONF_EXTERNAL_BASE_URL,
    CONF_MEDIA_FOLDER,
    CONF_ROOM_NAMES,
    CONF_SECRET,
    SIGNAL_INDEX_UPDATED,
    SSML_TOKEN_TTL,
    STREAM_PATH,
    STREAM_TOKEN_TTL,
)
from .index import MediaIndex, MediaItem, Playlist
from .tokens import sign_path

_LOGGER = logging.getLogger(__name__)


class AlexaHomeMediaManager:
    """One per config entry. Delegates control to Alexa Devices/Media entities."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        self.hass = hass
        self.entry = entry
        config = {**entry.data, **entry.options}
        self.entities: list[str] = list(config.get(CONF_ENTITIES, []))
        self.media_folder: str = config.get(CONF_MEDIA_FOLDER, "/media")
        self.external_base_url: str | None = (config.get(CONF_EXTERNAL_BASE_URL) or "").rstrip("/") or None
        self.secret: str = config.get(CONF_SECRET, "")
        self.room_names: dict[str, str] = self._parse_room_names(config.get(CONF_ROOM_NAMES, ""))
        self.index = MediaIndex(self.media_folder)
        self.index_ready = False
        self.indexing = False
        self.index_error: str | None = None
        self._index_lock = asyncio.Lock()
        self._index_task: asyncio.Task | None = None
        self._cache_path = Path(
            hass.config.path(".storage", "alexa_home_media", f"{entry.entry_id}.json")
        )
        self._queues: dict[str, list[MediaItem]] = {}
        self._queue_timers: dict[str, object] = {}

    @staticmethod
    def _parse_room_names(raw) -> dict[str, str]:
        rooms: dict[str, str] = {}
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
        for line in str(raw or "").splitlines():
            if "=" in line:
                entity_id, room = line.split("=", 1)
                rooms[entity_id.strip()] = room.strip()
        return rooms

    # -- index lifecycle ----------------------------------------------------
    async def async_load_cache(self) -> bool:
        """Load the last saved index immediately, if it matches this folder."""
        loaded = await self.hass.async_add_executor_job(
            self.index.load_cache, self._cache_path
        )
        if loaded:
            self.index_ready = True
            _LOGGER.debug(
                "Loaded cached index: %d tracks, %d playlists from %s",
                len(self.index.items), len(self.index.playlists), self._cache_path,
            )
        return loaded

    def start_background_refresh(self) -> None:
        """Start a full scan without blocking config-entry setup."""
        if self._index_task is not None and not self._index_task.done():
            return
        self.indexing = True
        self.index_error = None
        self._index_task = self.hass.async_create_background_task(
            self._async_scan_and_cache(),
            f"alexa_home_media index {self.entry.entry_id}",
        )

    async def async_refresh_index(self) -> None:
        """Refresh the index now (journal service / manual refresh).

        If a background scan is already running, wait for that one instead
        of starting a duplicate scan.
        """
        task = self._index_task
        if task is not None and not task.done():
            await asyncio.shield(task)
            return
        await self._async_scan_and_cache()

    async def async_stop(self) -> None:
        task = self._index_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _async_scan_and_cache(self) -> None:
        async with self._index_lock:
            self.indexing = True
            self.index_error = None
            try:
                index = MediaIndex(self.media_folder)
                await self.hass.async_add_executor_job(index.scan)
                await self.hass.async_add_executor_job(index.save_cache, self._cache_path)
                self.index = index
                self.index_ready = True
                _LOGGER.info(
                    "Indexed %d tracks, %d playlists in %s",
                    len(index.items), len(index.playlists), self.media_folder,
                )
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - surface in state + logs
                self.index_error = str(err)
                _LOGGER.exception("Failed to index media folder %s", self.media_folder)
            finally:
                self.indexing = False
                async_dispatcher_send(
                    self.hass, SIGNAL_INDEX_UPDATED, self.entry.entry_id
                )

    def _require_index_ready(self) -> None:
        if self.index_ready:
            return
        if self.indexing:
            raise HomeAssistantError(
                "The media library is still being indexed in the background. "
                "Try again shortly or call alexa_home_media.refresh_index."
            )
        if self.index_error:
            raise HomeAssistantError(f"Media indexing failed: {self.index_error}")
        raise HomeAssistantError(
            "The media library index is not ready. Call alexa_home_media.refresh_index."
        )

    # -- underlying integration detection -----------------------------------
    def _entity_registry_entry(self, entity_id: str):
        return er.async_get(self.hass).async_get(entity_id)

    def entity_platform(self, entity_id: str) -> str:
        entry = self._entity_registry_entry(entity_id)
        return entry.platform if entry is not None else "alexa_media"

    def _alexa_devices_notify_entity(self, entity_id: str, announce: bool) -> str:
        """Find the matching official Alexa Devices notify entity."""
        registry = er.async_get(self.hass)
        media_entry = registry.async_get(entity_id)
        if media_entry is None or not media_entry.device_id:
            raise HomeAssistantError(
                f"Cannot find the Alexa Devices device for {entity_id}"
            )
        wanted_key = "announce" if announce else "speak"
        for entry in registry.entities.values():
            if (
                entry.platform == "alexa_devices"
                and entry.device_id == media_entry.device_id
                and entry.translation_key == wanted_key
                and entry.entity_id.startswith("notify.")
            ):
                return entry.entity_id
        raise HomeAssistantError(
            f"Alexa Devices device for {entity_id} has no {wanted_key} notify entity"
        )

    async def _async_alexa_devices_notify(
        self, entity_id: str, message: str, announce: bool
    ) -> None:
        notify_entity = self._alexa_devices_notify_entity(entity_id, announce)
        await self.hass.services.async_call(
            "notify",
            "send_message",
            {"message": message},
            target={"entity_id": notify_entity},
            blocking=True,
        )

    # -- target resolution -------------------------------------------------
    def room_for_entity(self, entity_id: str) -> str:
        if entity_id in self.room_names:
            return self.room_names[entity_id]
        state = self.hass.states.get(entity_id)
        if state and state.attributes.get("friendly_name"):
            return str(state.attributes["friendly_name"])
        return entity_id.split(".", 1)[-1].replace("_", " ")

    def resolve_target(self, entity_id: str | None = None, room: str | None = None) -> str:
        if entity_id:
            if self.hass.states.get(entity_id) is None:
                raise HomeAssistantError(f"Unknown media player entity: {entity_id}")
            return entity_id
        if room:
            wanted = re.sub(r"[^a-z0-9 ]", " ", room.lower()).strip()
            wanted = " ".join(wanted.split())
            candidates = []
            for candidate in self.entities:
                names = {
                    " ".join(re.sub(r"[^a-z0-9 ]", " ", self.room_for_entity(candidate).lower()).split()),
                    " ".join(re.sub(r"[^a-z0-9 ]", " ", candidate.split(".", 1)[-1].replace("_", " ").lower()).split()),
                }
                if wanted in names:
                    return candidate
                if any(wanted in name or name in wanted for name in names):
                    candidates.append(candidate)
            if candidates:
                # Prefer "bedroom dot" over "bedroom" when both contain the query.
                return max(candidates, key=lambda c: len(self.room_for_entity(c)))
            raise HomeAssistantError(
                f"No Echo configured for room '{room}'. Configured: "
                + ", ".join(self.room_for_entity(e) for e in self.entities)
            )
        if len(self.entities) == 1:
            return self.entities[0]
        raise HomeAssistantError("Specify entity_id or room - more than one Echo is configured")

    # -- URLs ---------------------------------------------------------------
    def external_base(self) -> str:
        base = self.external_base_url
        if not base:
            try:
                base = get_url(self.hass, prefer_external=True, allow_internal=False)
            except Exception:  # noqa: BLE001 - get_url raises NoURLAvailable
                base = None
        ok, reason = validate_external_base_url(base)
        if not ok:
            raise HomeAssistantError(f"Cannot build a stream URL Amazon can fetch: {reason}")
        return base.rstrip("/")

    def signed_stream_url(self, item: MediaItem, ttl: int = STREAM_TOKEN_TTL) -> str:
        token = sign_path(item.relative_path, self.secret, ttl)
        filename = quote(item.relative_path.rsplit("/", 1)[-1])
        return f"{self.external_base()}{STREAM_PATH}/{token}/{filename}"

    # -- delegation to the Alexa integration --------------------------------
    async def _delegate(self, service: str, entity_id: str, data: dict | None = None) -> None:
        await self.hass.services.async_call(
            "media_player", service, data or {}, target={"entity_id": entity_id}, blocking=True
        )

    async def async_custom_command(self, entity_id: str, command: str) -> None:
        """Send a spoken-style command to the Echo."""
        if self.entity_platform(entity_id) == "alexa_devices":
            entry = self._entity_registry_entry(entity_id)
            if entry is None or not entry.device_id:
                raise HomeAssistantError(
                    f"Cannot find the Alexa Devices device for {entity_id}"
                )
            await self.hass.services.async_call(
                "alexa_devices",
                "send_text_command",
                {"device_id": entry.device_id, "text_command": command},
                blocking=True,
            )
            return
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "custom", "media_content_id": command},
        )

    async def async_announce(self, entity_id: str, message: str, announce: bool = True) -> None:
        if self.entity_platform(entity_id) == "alexa_devices":
            await self._async_alexa_devices_notify(entity_id, message, announce)
            return
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "announce" if announce else "tts", "media_content_id": message},
        )

    async def _async_play_ssml(self, entity_id: str, ssml: str) -> None:
        if self.entity_platform(entity_id) == "alexa_devices":
            await self._async_alexa_devices_notify(entity_id, ssml, False)
            return
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "tts", "media_content_id": ssml},
        )

    async def async_transport(self, entity_id: str, action: str) -> None:
        if action in {"pause", "stop"}:
            self._cancel_queue(entity_id)
        service = {
            "pause": "media_pause", "stop": "media_stop", "resume": "media_play",
            "play": "media_play", "next": "media_next_track", "previous": "media_previous_track",
            "volume_up": "volume_up", "volume_down": "volume_down",
        }[action]
        if action == "next" and self._queues.get(entity_id):
            await self._play_next_in_queue(entity_id)
            return
        await self._delegate(service, entity_id)

    # -- local playback -------------------------------------------------------
    async def async_play_item(self, entity_id: str, item: MediaItem) -> dict:
        """Play one local track. Short MP3 via SSML; anything else is an
        honest error pointing at the Alexa skill AudioPlayer route, because
        an Echo will not fetch arbitrary local files any other way."""
        eligible, reason = ssml_eligibility(item)
        if not eligible:
            raise HomeAssistantError(
                f"'{item.title}' cannot play on an Echo from Home Assistant directly: {reason}. "
                "Ask via the Alexa skill instead: 'Alexa, ask home media to play "
                f"{item.title}', or transcode it to MP3 48 kbps 24 kHz under 240s."
            )
        url = self.signed_stream_url(item, ttl=SSML_TOKEN_TTL)
        ssml = build_ssml_audio(url)
        await self._async_play_ssml(entity_id, ssml)
        return {"route": "ssml", "title": item.title, "entity_id": entity_id, "duration": item.duration}

    async def async_play_items(self, entity_id: str, items: list[MediaItem]) -> dict:
        if not items:
            raise HomeAssistantError("Nothing to play")
        self._cancel_queue(entity_id)
        self._queues[entity_id] = list(items[1:])
        result = await self.async_play_item(entity_id, items[0])
        self._schedule_next(entity_id, items[0])
        result["queued"] = len(items) - 1
        return result

    def _schedule_next(self, entity_id: str, item: MediaItem) -> None:
        if not self._queues.get(entity_id) or not item.duration:
            return

        @callback
        def _advance(_now) -> None:
            self.hass.async_create_task(self._play_next_in_queue(entity_id))

        self._queue_timers[entity_id] = async_call_later(self.hass, item.duration + 2, _advance)

    async def _play_next_in_queue(self, entity_id: str) -> None:
        queue = self._queues.get(entity_id) or []
        if not queue:
            return
        item, self._queues[entity_id] = queue[0], queue[1:]
        await self.async_play_item(entity_id, item)
        self._schedule_next(entity_id, item)

    def _cancel_queue(self, entity_id: str) -> None:
        self._queues.pop(entity_id, None)
        timer = self._queue_timers.pop(entity_id, None)
        if callable(timer):
            timer()

    async def async_play_by_name(
        self, name: str, entity_id: str | None = None, room: str | None = None,
        source: str | None = None,
    ) -> dict:
        target = self.resolve_target(entity_id, room)
        if source:  # streaming service: Alexa itself does the playing
            await self.async_custom_command(target, f"play {name} on {source}")
            return {"route": "custom_command", "title": name, "entity_id": target, "source": source}
        self._require_index_ready()
        playlist = self.index.find_playlist(name)
        item = self.index.best_match(name)
        # Prefer a playlist only when it matches at least as well as a track.
        if playlist and (item is None or "playlist" in name.lower()):
            items = self.index.playlist_items(playlist)
            if items:
                return await self.async_play_items(target, items)
        if item is None:
            raise HomeAssistantError(
                f"No local media matches '{name}' in {self.media_folder} "
                f"({len(self.index.items)} tracks indexed)"
            )
        return await self.async_play_item(target, item)

    async def async_play_url(self, entity_id: str, url: str, title: str | None = None) -> dict:
        ok, reason = validate_external_base_url(url.rsplit("/", 1)[0] if "/" in url else url)
        if not url.lower().startswith("https://") or not url.lower().split("?")[0].endswith(".mp3"):
            raise HomeAssistantError(
                "play_url on an Echo needs a public HTTPS MP3 (SSML audio limits: "
                f"48 kbps, 16/22.05/24 kHz, <=240s). {reason if not ok else ''}".strip()
            )
        await self._async_play_ssml(entity_id, build_ssml_audio(url))
        return {"route": "ssml_url", "title": title or url, "entity_id": entity_id}

    def resolve_for_skill(self, name: str, room: str | None = None) -> dict:
        """Payload for the Alexa skill: a signed stream URL + queue."""
        self._require_index_ready()
        playlist = self.index.find_playlist(name)
        item = self.index.best_match(name)
        items: list[MediaItem] = []
        if playlist and (item is None or "playlist" in name.lower()):
            items = self.index.playlist_items(playlist)
        elif item is not None:
            items = [item]
        if not items:
            raise HomeAssistantError(f"No local media matches '{name}'")
        first = items[0]
        eligible, _ = ssml_eligibility(first)
        return {
            "title": first.title,
            "artist": first.artist,
            "duration": first.duration,
            "ssml_eligible": eligible,
            "stream_url": self.signed_stream_url(first),
            "queue": [
                {"title": i.title, "duration": i.duration, "stream_url": self.signed_stream_url(i)}
                for i in items[1:]
            ],
            "room": room,
        }
