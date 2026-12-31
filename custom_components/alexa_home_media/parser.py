"""Pure voice-command parser. No Home Assistant imports (unit-testable)."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class VoiceCommand:
    action: str  # play, pause, stop, resume, next, previous, volume_up, volume_down, announce
    title: str | None = None
    room: str | None = None
    source: str | None = None  # e.g. "spotify", "amazon music" -> Alexa custom command
    message: str | None = None
    raw: str = ""


_SOURCES = ("amazon music", "spotify", "apple music", "youtube music", "tidal", "deezer", "pandora", "iheart")
_FILLER = re.compile(r"^(?:alexa|hey alexa|please|can you|could you)[, ]+", re.I)


def _clean(text: str) -> str:
    text = " ".join((text or "").strip().split())
    text = _FILLER.sub("", text)
    return text.strip(" .!?")


def _split_room(text: str) -> tuple[str, str | None]:
    """Split a trailing 'in/on the <room>' off a phrase."""
    # "in <room>" or "on the <room> echo" -- plain "on <source>" is a
    # streaming service (handled by the caller), never a room.
    match = re.search(
        r"\s+(?:in\s+(?:the\s+)?|on\s+the\s+)([a-z0-9][a-z0-9 '\-]*?)(?:\s+echo)?$",
        text, re.I,
    )
    if not match:
        return text, None
    room = match.group(1).strip().lower()
    # Guard against titles that legitimately end in "in <word>" being mangled
    # only when the room part is long; a room is at most three words.
    if len(room.split()) > 3:
        return text, None
    return text[: match.start()].strip(), room


def parse_voice_command(text: str) -> VoiceCommand:
    raw = text or ""
    cleaned = _clean(raw)
    low = cleaned.lower()

    if not low:
        return VoiceCommand(action="unknown", raw=raw)

    # Announce: "announce dinner is ready [in the kitchen]"
    match = re.match(r"^(?:announce|say|tell everyone)\s+(.+)$", cleaned, re.I)
    if match:
        message, room = _split_room(match.group(1))
        return VoiceCommand(action="announce", message=message, room=room, raw=raw)

    # Transport controls, optionally room-scoped.
    transport = [
        (r"^(?:pause|hold on)\b", "pause"),
        (r"^(?:stop|silence|quiet|turn (?:it )?off)\b", "stop"),
        (r"^(?:resume|continue|unpause|play again)\b", "resume"),
        (r"^(?:next|skip)(?:\s+(?:song|track))?\b", "next"),
        (r"^(?:previous|last|back)(?:\s+(?:song|track))?\b", "previous"),
        (r"^(?:volume up|louder|turn (?:it )?up)\b", "volume_up"),
        (r"^(?:volume down|quieter|softer|turn (?:it )?down)\b", "volume_down"),
    ]
    for pattern, action in transport:
        if re.match(pattern, low):
            _, room = _split_room(cleaned)
            return VoiceCommand(action=action, room=room, raw=raw)

    # Play: "play <title> [on spotify] [in the kitchen]"
    match = re.match(r"^play\s+(.+)$", cleaned, re.I)
    if match:
        rest, room = _split_room(match.group(1))
        source = None
        for candidate in _SOURCES:
            suffix = re.search(rf"\s+on\s+{re.escape(candidate)}$", rest, re.I)
            if suffix:
                source = candidate
                rest = rest[: suffix.start()].strip()
                break
        title = re.sub(r"^(?:the\s+)?(?:song|track|album|playlist)\s+", "", rest, flags=re.I).strip()
        return VoiceCommand(action="play", title=title or None, room=room, source=source, raw=raw)

    return VoiceCommand(action="unknown", raw=raw)
