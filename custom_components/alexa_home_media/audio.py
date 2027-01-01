"""Echo playback-route logic. No Home Assistant imports.

Echo devices do not accept arbitrary MP3s through media_player.play_media.
The routes that actually work, in order of preference:

1. Alexa skill AudioPlayer directive streaming a signed HTTPS URL
   (long-form, any duration) -- handled by the skill in /skill.
2. SSML <audio> inside a TTS announcement, fetched by Amazon's servers:
   public HTTPS, MP3 only, 48 kbps, 16/22.05/24 kHz, <= 240 seconds.
3. Alexa custom command ("play X on Spotify") via Alexa Devices or
   Alexa Media Player, for streaming services -- never for local files.
"""

from __future__ import annotations

from urllib.parse import urlparse
from xml.sax.saxutils import escape

SSML_MAX_SECONDS = 240
SSML_SAMPLE_RATES = {16000, 22050, 24000}
SSML_MAX_BITRATE = 64000


def ssml_eligibility(item) -> tuple[bool, str]:
    """Return (eligible, reason) for playing a MediaItem via SSML <audio>."""
    if item.extension != ".mp3":
        return False, f"SSML audio needs MP3, this file is {item.extension or 'unknown'}"
    if item.duration is None:
        return False, "duration unknown (install mutagen / check the file) - cannot verify the 240s SSML limit"
    if item.duration > SSML_MAX_SECONDS:
        return False, f"{item.duration:.0f}s exceeds the 240s SSML limit - use the Alexa skill route"
    if item.sample_rate is not None and item.sample_rate not in SSML_SAMPLE_RATES:
        return False, f"sample rate {item.sample_rate} Hz is not 16000/22050/24000 Hz"
    if item.bitrate is not None and item.bitrate > SSML_MAX_BITRATE:
        return False, f"bitrate {item.bitrate // 1000} kbps exceeds the ~48 kbps SSML spec"
    return True, "ok"


def build_ssml_audio(url: str, intro: str | None = None) -> str:
    parts = ["<speak>"]
    if intro:
        parts.append(escape(intro))
    parts.append(f'<audio src="{escape(url, {chr(34): "&quot;"})}"/>')
    parts.append("</speak>")
    return "".join(parts)


def validate_external_base_url(url: str | None) -> tuple[bool, str]:
    """Amazon's servers fetch the audio, so the URL must be public HTTPS."""
    if not url:
        return False, "no external URL configured (set one in the integration options, or use Nabu Casa)"
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return False, "external URL must be https - Amazon will not fetch http or self-signed URLs"
    host = (parsed.hostname or "").lower()
    if not host or host in {"localhost"} or host.endswith(".local"):
        return False, "external URL host is local-only - Amazon's servers cannot reach it"
    if host.replace(".", "").isdigit():  # bare IP: almost always LAN / bad cert
        return False, "external URL is a bare IP address - use a public hostname with a valid certificate"
    return True, "ok"
