"""Runtime manager: index, target resolution and playback routing."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.network import get_url

from .audio import build_ssml_audio, ssml_eligibility, validate_external_base_url
from .const import (
    CONF_ENTITIES,
    CONF_EXTERNAL_BASE_URL,
    CONF_MEDIA_FOLDER,
    CONF_ROOM_NAMES,
    CONF_SECRET,
    SSML_TOKEN_TTL,
    STREAM_PATH,
    STREAM_TOKEN_TTL,
)
from .index import MediaIndex, MediaItem, Playlist
from .tokens import sign_path

_LOGGER = logging.getLogger(__name__)


class AlexaHomeMediaManager:
    """One per config entry. Delegates device control to alexa_media entities."""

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

    async def async_refresh_index(self) -> None:
        await self.hass.async_add_executor_job(self.index.scan)
        _LOGGER.debug(
            "Indexed %d tracks, %d playlists in %s",
            len(self.index.items), len(self.index.playlists), self.media_folder,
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
            wanted = re.sub(r"[^a-z0-9 ]", "", room.lower()).strip()
            for candidate in self.entities:
                names = {self.room_for_entity(candidate).lower(), candidate.split(".", 1)[-1].replace("_", " ")}
                if wanted in names or any(wanted in name or name in wanted for name in names):
                    return candidate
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

    # -- delegation to Alexa Media Player -----------------------------------
    async def _delegate(self, service: str, entity_id: str, data: dict | None = None) -> None:
        await self.hass.services.async_call(
            "media_player", service, data or {}, target={"entity_id": entity_id}, blocking=True
        )

    async def async_custom_command(self, entity_id: str, command: str) -> None:
        """Send a spoken-style command through Alexa Media Player."""
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "custom", "media_content_id": command},
        )

    async def async_announce(self, entity_id: str, message: str, announce: bool = True) -> None:
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "announce" if announce else "tts", "media_content_id": message},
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
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "tts", "media_content_id": ssml},
        )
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
        await self._delegate(
            "play_media", entity_id,
            {"media_content_type": "tts", "media_content_id": build_ssml_audio(url)},
        )
        return {"route": "ssml_url", "title": title or url, "entity_id": entity_id}

    def resolve_for_skill(self, name: str, room: str | None = None) -> dict:
        """Payload for the Alexa skill: a signed stream URL + queue."""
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
