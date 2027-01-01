# Alexa Home Media v0.1.2

Fixes from the first real Home Assistant (2026.12) installation and adds
support for the official **Alexa Devices** integration alongside Alexa
Media Player.

## Fixes
- **Non-blocking startup:** setup loads the cached library index when
  present, or scans in the background when missing. Large CIFS/SMB
  libraries no longer block HA bootstrap. The cache lives under
  `.storage/alexa_home_media/<entry_id>.json`.
- **Faster scans:** mutagen tag probing is parallelised across 8 worker
  threads, and cache JSON is written atomically.
- **Assist intents register correctly:** added the
  `async_setup_intents` platform entry point, idempotent registration,
  and error-safe handlers.
- **Rooms survive wildcard slots:** Assist handlers re-parse the original
  utterance so ``play Judith in the kitchen`` keeps both title and room,
  and bad rooms produce a spoken, specific error.
- **No duplicated wrapper names/IDs:** wrapper entities are named
  ``Home Media`` under a room-named device, so fresh installs get
  ``media_player.kitchen_home_media`` instead of
  ``media_player.kitchen_kitchen_home_media``.
- **Config flow discovers both integrations:** Echoes from
  `alexa_devices` and `alexa_media` are listed.
- **Agent installer** discovers Echoes from either integration.
- **Public reverse proxy support:** documented Caddy/nginx-style HTTPS
  setup (`external_url` + HA trusted proxy settings); tested with a
  Let's Encrypt certificate.

## Official Alexa Devices support
- Announcements use the matching `notify.*_announce` entity.
- TTS/SSML uses the matching `notify.*_speak` entity.
- Custom commands (*"play Metallica on Spotify"*) use
  `alexa_devices.send_text_command`.
- Wrapper `play_media` media types `custom`, `announce` and `tts` route
  through the same manager abstraction, so automations work with either
  integration.
- Manifest lists `alexa_devices` as an optional `after_dependencies`.

## Tests
All unit tests pass, including new index cache and parallel-scan tests
and mixed Alexa Devices / Alexa Media Player discovery tests.

MIT licensed. Not affiliated with Amazon or Home Assistant.
