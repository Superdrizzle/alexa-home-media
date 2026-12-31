# Alexa skill setup — "home media"

This is the route that plays full songs: the Echo streams the file
from Home Assistant via the Alexa **AudioPlayer** interface, using a
signed HTTPS URL minted by the integration.

## Steps

1. Go to the [Alexa developer console](https://developer.amazon.com/alexa/console/ask)
   → Create Skill → name **Home Media**, locale English (US),
   model **Custom**, hosting **Provision your own** (Lambda).
2. Invocation name: **home media**
   ("Alexa, ask home media to play …").
3. Interaction model → JSON Editor → paste
   [`interaction_model.json`](interaction_model.json) → Save → Build.
   Edit the `TITLE` and `ROOM` slot values to your own library/rooms —
   they are examples that teach Alexa the shape of the phrases.
4. Interfaces → enable **Audio Player** → Save → Build again.
5. Create an AWS Lambda (Python 3.12) with
   [`lambda_function.py`](lambda_function.py) as the handler
   (`lambda_function.lambda_handler`). Add the Alexa Skills Kit
   trigger with your skill ID.
6. Lambda environment variables (never hardcode these):
   - `HA_BASE_URL` — public HTTPS URL of Home Assistant, e.g.
     `https://your-instance.ui.nabu.casa` (no trailing slash)
   - `HA_TOKEN` — Home Assistant long-lived access token
     (HA profile → Security → Long-lived access tokens). Use a
     dedicated HA user for the skill so you can revoke it alone.
7. In the skill's Endpoint settings, paste the Lambda ARN.
8. Test in the console simulator, then on a real Echo:
   - "Alexa, ask home media to play midnight drive"
   - "Alexa, ask home media to play workout mix in the kitchen"
   - "Alexa, pause" / "Alexa, resume" while it plays

## How it works

PlayIntent → Lambda calls HA service
`alexa_home_media.resolve_by_name` (`?return_response=true`) with the
bearer token → integration fuzzy-matches the title and returns a
signed, expiring stream URL (+ queue for playlists) → Lambda returns
an `AudioPlayer.Play` directive (or SSML `<audio>` for short eligible
MP3s) → Echo streams from HA over HTTPS with range requests.

## Troubleshooting

- **"I could not reach Home Assistant"** — check `HA_BASE_URL` is
  public HTTPS (Nabu Casa / reverse proxy), `HA_TOKEN` is valid, and
  the integration is configured. Test the service in HA Developer
  Tools → Actions → `alexa_home_media.resolve_by_name`.
- **Skill plays nothing / stream error** — the signed URL must be
  fetchable by Amazon: valid certificate, no LAN IP, file format the
  Echo accepts (MP3/AAC safest; FLAC/OGG/WAV may fail on AudioPlayer —
  keep an MP3 copy for Echo playback).
- **Alexa misunderstands titles** — add your real titles/artists as
  `TITLE` slot values and rebuild the model.
