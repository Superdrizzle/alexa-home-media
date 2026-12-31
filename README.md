![Alexa Home Media](docs/branding/banner.png)

# Alexa Home Media

*Your media. Alexa's voice.*

Play your **Home Assistant local media library** on Amazon Echo devices,
by voice — built as a companion to
[Alexa Media Player](https://github.com/alandtse/alexa_media_player),
which keeps owning the Amazon login and the Echo entities. This
integration never sees your Amazon credentials.

> **Status: v0.1.1, not yet tested on a real Home Assistant / Echo.**
> Unit tests cover the parser, index/search, signed tokens, skill
> responses and the agent installer. First install is the real test —
> please report what breaks.

## Install in 3 taps

1. [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Superdrizzle&repository=alexa-home-media&category=integration)
   Confirm adding the repository, then **Download**.
2. **Restart** Home Assistant.
3. [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=alexa_home_media)
   Pick your Echos + media folder (defaults pre-filled).

Prerequisites: Alexa Media Player working with Echo entities, and
public HTTPS (Nabu Casa) for Echo audio fetching — see below.

**AI agent installing this?** Read [AGENT_INSTALL.md](AGENT_INSTALL.md)
— one stdlib script (`agent/install.py`), exact API calls, exit codes,
and the complete list of human-only steps up front.

## What it does

- One wrapper `media_player` entity per Echo (e.g.
  `media_player.kitchen_home_media`) delegating play/pause/stop/volume/
  next/previous to the underlying Alexa Media Player entity.
- **Browse** your local library from the HA media browser: all tracks,
  folders, playlists (folders and `.m3u`).
- **Fuzzy play-by-name**: `alexa_home_media.play_by_name` with
  `name: midnight drive`, `room: kitchen`.
- **Voice, three ways:**
  1. Alexa skill — *"Alexa, ask home media to play midnight drive"*
     (long-form streaming, the reliable route for full songs).
  2. Home Assistant Assist custom sentences — *"play midnight drive in
     the kitchen"*, *"pause in the bedroom"*.
  3. Alexa Routine → HA script calling `alexa_home_media.voice_command`.
- Announcements/TTS and Alexa custom commands
  (*"play Metallica on Spotify"*) through Alexa Media Player.
- Signed, expiring stream URLs with HTTP range support. No directory
  listing, no unauthenticated browsing, path-traversal blocked.

## The hard limit you need to know

**Echo devices will not play arbitrary local MP3s via
`media_player.play_media`.** There are exactly two routes that work:

| Route | Works for | Limits |
|---|---|---|
| Alexa skill AudioPlayer streaming a signed HTTPS URL from HA | Full songs, playlists, any duration | Needs the custom skill set up (below) + public HTTPS |
| SSML `<audio>` in a TTS announcement, fetched by Amazon's servers | Short clips, jingles, notifications | Public HTTPS, MP3 only, 48 kbps, 16/22.05/24 kHz, **max 240 seconds** |

So from Home Assistant automations, a normal 320 kbps song **cannot**
just be pushed to an Echo — the integration will tell you that plainly
instead of failing silently. Ask via the skill and it streams fine.
Transcode a clip to MP3 48 kbps / 24 kHz / under 240s and HA can push
it directly:

```bash
ffmpeg -i clip.mp3 -ac 2 -codec:a libmp3lame -b:a 48k -ar 24000 clip-echo.mp3
```

## Prerequisites

1. **Alexa Media Player installed and working** in Home Assistant, with
   your Echo `media_player` entities present. This integration depends
   on it (unofficial Amazon API — it can break when Amazon changes
   things; that risk is inherited, not added).
2. **A public HTTPS URL for Home Assistant** — Nabu Casa remote access
   or your own reverse proxy with a valid certificate. Amazon's
   servers fetch the audio, so LAN IPs, `.local` names, plain HTTP and
   self-signed certificates will not work. The config flow rejects
   those up front.
3. Local audio files somewhere HA can read (default `/media`):
   mp3, m4a, aac, ogg, wav, flac, plus `.m3u` playlists.

## Install (HACS)

1. HACS → Integrations → ⋮ → Custom repositories → add this repo
   (category: Integration).
2. Install **Alexa Home Media**, restart Home Assistant.
3. Settings → Devices & Services → Add Integration → **Alexa Home
   Media**. Pick your Echo entities, media folder, external URL
   (blank = HA external URL / Nabu Casa), and optional room names
   (`media_player.kitchen_echo=kitchen`, one per line).

Manual install: copy `custom_components/alexa_home_media/` into
`<config>/custom_components/` and restart.

## Voice setup

### Alexa skill (recommended for music)

Full steps in [skill/README.md](skill/README.md). Short version:
create a custom skill, invocation name **home media**, paste
`skill/interaction_model.json`, enable the **AudioPlayer** interface,
deploy `skill/lambda_function.py` with `HA_BASE_URL` and `HA_TOKEN`
environment variables (HA long-lived access token — never hardcode it).

Then: *"Alexa, ask home media to play workout mix"*.

### Home Assistant Assist

Copy `custom_sentences/en/alexa_home_media.yaml` to
`<config>/custom_sentences/en/` and restart HA. Then Assist understands
*"play midnight drive in the kitchen"*, *"volume up in the bedroom"*,
*"announce dinner is ready"*.

Note the SSML limit applies to Assist-triggered local playback (HA is
pushing). For full songs, the Alexa skill route is the one that works.

### Alexa Routine alternative

Create a Routine with a phrase trigger ("play my music") that runs a
custom action / smart-home scene exposed from HA, where the HA script
calls:

```yaml
action: alexa_home_media.voice_command
data:
  text: "play workout mix in the kitchen"
```

## Services

| Service | Purpose |
|---|---|
| `alexa_home_media.play_by_name` | Fuzzy-match track/playlist, play on Echo (`name`, `room`/`entity_id`, optional `source: spotify`) |
| `alexa_home_media.play_url` | Public HTTPS MP3 via SSML (limits above) |
| `alexa_home_media.announce` | Speak a message on an Echo |
| `alexa_home_media.voice_command` | Parse "play X in the kitchen" / "pause in the bedroom" / "announce …" |
| `alexa_home_media.resolve_by_name` | Signed stream URL(s) — used by the skill Lambda |
| `alexa_home_media.refresh_index` | Rescan the media folder |

## Security

- Stream URLs are HMAC-signed, single-file, and expire (1 h for SSML
  clips, 6 h for skill queues). The signing secret is generated at
  setup and stored in the config entry.
- The stream endpoint serves exactly the file in the token. No
  listing, no browsing, `../` traversal rejected.
- Anyone holding a signed URL can fetch that one file until it
  expires — treat URLs like temporary keys, and use HTTPS so they
  aren't sniffable in transit.
- The skill Lambda holds an HA long-lived token in its environment.
  Scope it to a dedicated HA user if you want it revocable on its own.

## Limitations

- Depends on Alexa Media Player's unofficial Amazon API.
- HA-pushed local playback is SSML-limited (above); full songs go
  through the skill.
- Playlist queueing from HA advances on a timer based on track
  duration; pausing on the Echo itself can desync it. The skill queue
  uses AudioPlayer enqueue and doesn't have this problem.
- Resume in the skill restarts the last title (no offset persistence
  yet).
- Not tested on real hardware yet (v0.1.1).

## Development

```bash
python3 -m unittest discover -s tests -v   # no HA install needed
python3 -m compileall custom_components skill
```

Pure logic (parser, index, tokens, SSML rules) has no HA imports and is
unit-tested standalone. The HA layer (config flow, entities, view,
intents) needs a real HA instance to verify.

MIT licensed. Not affiliated with Amazon or Home Assistant.
