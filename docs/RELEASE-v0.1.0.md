# Alexa Home Media v0.1.0

*Your media. Alexa's voice.*

Play your Home Assistant local media library on Amazon Echo devices, by
voice — a companion to Alexa Media Player, which keeps owning the Amazon
login and Echo entities. This integration never sees your Amazon
credentials.

## Features
- Wrapper `media_player` entity per Echo, delegating transport/volume to
  Alexa Media Player
- Browse local library in HA media browser: tracks, folders, playlists
  (folders + `.m3u`)
- Fuzzy play-by-name service: `alexa_home_media.play_by_name`
- Voice three ways: Alexa skill ("Alexa, ask home media to play…",
  long-form streaming), HA Assist custom sentences, Alexa Routine → HA
  script
- Announcements/TTS + Alexa custom commands via Alexa Media Player
- Signed, expiring stream URLs with range support; no directory listing,
  path traversal blocked
- Branding: house + speaker mark, banner/logo/social/brand board in
  `docs/branding/`

## Prerequisites
1. **Alexa Media Player** installed and working in Home Assistant, Echo
   `media_player` entities present (unofficial Amazon API — inherited risk).
2. **Public HTTPS URL for Home Assistant** (Nabu Casa or reverse proxy
   with valid certificate) — Amazon's servers fetch the audio.
3. Echo limit: arbitrary local MP3s can't be pushed via
   `media_player.play_media`. Full songs stream via the Alexa skill;
   short clips (MP3 48 kbps, ≤240s) via SSML audio. See README.

## Install
HACS custom repository `Superdrizzle/alexa-home-media`, or manual copy to
`<config>/custom_components/`. Restart HA, add the integration, pick
Echos + media folder. Copy custom sentences for Assist; create the Alexa
skill per `skill/README.md` for full-song voice playback.

## Honest status
**Not yet tested on a real Home Assistant / Echo.** 22/22 unit tests pass
(parser, index/search, signed tokens, skill responses). First install is
the real test — please report what breaks.

MIT licensed. Not affiliated with Amazon or Home Assistant.
