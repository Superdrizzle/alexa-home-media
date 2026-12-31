# Alexa Home Media v0.1.1

*Your media. Alexa's voice.*

Install is now agent-friendly — the complicated part is automated.

## What's new
- **Install in 3 taps** at the top of the README: My Home Assistant
  badges to add the HACS repository, restart, add the integration.
- **`AGENT_INSTALL.md`** — machine-readable runbook for an AI agent:
  human-only steps listed up front (admin token, Alexa Media Player
  login, Nabu Casa HTTPS), exact API calls with verified/unverified
  marked, failure decision tree, verification checklist.
- **`agent/install.py`** — stdlib-only installer. Reads `HA_URL` /
  `HA_TOKEN` from env, discovers Alexa Media Player Echo entities,
  adds + downloads via HACS websocket API (Marketplace on HA 2026.11+),
  restarts HA, drives the config flow over REST, verifies wrapper
  entities + services. `--dry-run`, stable exit codes, JSON status.
- **`agent/install.sh`** — SSH/terminal fallback: release tarball →
  copy into `/config` → `ha core restart`.
- 10 new installer unit tests (32 total, all passing).

## Prerequisites (unchanged)
Alexa Media Player working in HA with Echo entities; public HTTPS
(Nabu Casa) so Amazon can fetch audio. Echo arbitrary-MP3 limits as
documented in the README.

## Honest status
**Not yet tested on a real Home Assistant / Echo**, including the new
installer. HACS/Marketplace websocket commands are source-derived
(HACS 2.0.5), not officially documented; Marketplace custom-repo add
is UI-only (one human tap) because its API payload is unverified.
First install is the real test — please report what breaks.

MIT licensed. Not affiliated with Amazon or Home Assistant.
