# Agent install — Alexa Home Media

Machine-readable install runbook for an AI agent. Goal: installed,
configured, verified, with the human doing only the steps in §1.

> **Status:** config flow, services, Assist intents and official
> **Alexa Devices** announce/command routing were validated on Home
> Assistant 2026.12. HACS/Marketplace websocket calls remain
> source-derived — read every response, stop on surprises, report them.

## 1. Human input (the complete list — ask once, up front)

1. **Admin long-lived token**: HA profile (sidebar bottom) → Security →
   Long-lived access tokens → Create token. Shown once. Human puts it
   in the agent's secret store / env as `HA_TOKEN`; never in chat,
   never committed. Also `HA_URL` (e.g. `http://192.168.0.106:8123`
   from the LAN, or the Nabu Casa URL).
2. **Official Alexa Devices or Alexa Media Player logged in** with Echo
   `media_player` entities present (Amazon login is a human step; this
   integration never sees Amazon credentials).
3. **Public HTTPS for HA** (Nabu Casa remote access or reverse proxy)
   so Amazon's servers can fetch audio. Without it, install still
   works but Echo playback of local files will not.
4. On **HA 2026.11+ (Marketplace)** only: one tap to add the custom
   repository (link in §3) — its add API is unverified, we don't send it.

Everything else below is agent work.

## 2. Fast path (one command)

```bash
export HA_URL=http://192.168.0.106:8123   # or Nabu Casa URL
export HA_TOKEN=…                          # from secret store, not chat
curl -fsSLO https://raw.githubusercontent.com/Superdrizzle/alexa-home-media/main/agent/install.py
python3 agent/install.py --dry-run   # plan + prerequisite check, no changes
python3 agent/install.py             # install + configure + verify
python3 agent/install.py --test-announce   # optional: speak on first Echo
```

Stdlib-only Python 3.10+. Final stdout line is JSON status; logs on
stderr. Exit codes: `0` ok · `2` missing env · `3` human prerequisite
missing · `4` human store tap needed (links in JSON) · `5` HA API
error · `6` verification failed. Useful flags: `--media-folder`,
`--external-url`, `--entities a,b`, `--room-names`, `--skip-store`
(files already present), `--poll-seconds 300` (wait for the human tap).

What it does: `GET /api/config` → websocket
`config/entity_registry/list` (find `platform: alexa_devices` or
`alexa_media` Echos) → HACS/Marketplace add+download → restart + poll →
REST config flow → verify wrapper entities + services. Startup no longer
waits for a full library scan; indexing runs in the background and is
cached under `.storage/alexa_home_media/`.

## 3. Human 3-tap path (give these links verbatim)

1. Add repository + Download:
   https://my.home-assistant.io/redirect/hacs_repository/?owner=Superdrizzle&repository=alexa-home-media&category=integration
2. Restart Home Assistant.
3. Add integration:
   https://my.home-assistant.io/redirect/config_flow_start/?domain=alexa_home_media

Then the agent re-runs `install.py --skip-store` to configure/verify,
or the human picks Echos + media folder in the form (defaults are
pre-filled: all Echos, `/media`).

## 4. API reference (exact calls, verified level marked)

Auth on every REST call: `Authorization: Bearer $HA_TOKEN`.
Websocket: `ws(s)://<host>/api/websocket`, server sends
`auth_required`, reply `{"type":"auth","access_token":"$HA_TOKEN"}`,
wait `auth_ok`, then commands carry incrementing `id`.

| Step | Call | Verified |
|---|---|---|
| HA version/external URL | `GET /api/config` → `version`, `external_url` | ✅ official |
| Entity registry | ws `{"id":1,"type":"config/entity_registry/list"}` | ✅ official |
| Services | `GET /api/services` or ws `get_services` | ✅ official |
| HACS info/list | ws `hacs/info`, `hacs/repositories/list` `{"categories":["integration"]}` | ⚠️ source-derived (HACS 2.0.5) |
| HACS add custom repo | ws `{"type":"hacs/repositories/add","repository":"https://github.com/Superdrizzle/alexa-home-media","category":"integration"}` — ack unreliable, **re-list and find `full_name`** | ⚠️ source-derived |
| HACS download | ws `{"type":"hacs/repository/download","repository":"<numeric id from list>","version":"v0.1.2"}` | ⚠️ source-derived |
| Marketplace list/install (HA 2026.11+) | ws `marketplace/repositories/list`, `{"type":"marketplace/repository/install","repository":"<id>"}` | ⚠️ source-derived |
| Marketplace add custom repo | UI only: Settings → Marketplace → Add from link. `marketplace/repositories/add` payload **unverified — do not send** | ❌ |
| Restart | `POST /api/services/homeassistant/restart` `{}` then poll `GET /api/` | ✅ official action |
| Config entries | `GET /api/config/config_entries/entry` | ⚠️ frontend-internal, corroborated |
| Start config flow | `POST /api/config/config_entries/flow` `{"handler":"alexa_home_media"}` | ⚠️ frontend-internal, corroborated |
| Submit flow step | `POST /api/config/config_entries/flow/<flow_id>` raw input dict (below) until `type:"create_entry"` | ⚠️ frontend-internal, corroborated |

Config-flow submit body for this integration:

```json
{"entities":["media_player.kitchen_echo"],"media_folder":"/media",
 "external_base_url":"","room_names":""}
```

`external_base_url` blank = HA `external_url`/Nabu Casa.
`room_names`: optional `entity_id=room` lines.

Version gate: HA **2026.11+** replaced HACS with built-in
Marketplace; `hacs/*` returns `unknown_command` there. The
`hacs_repository` My link still works on both. `install.py` tries
HACS first, then Marketplace, and fails closed to the links.

## 5. Shell fallback (agent has SSH/terminal on HA host)

```bash
curl -fsSL https://raw.githubusercontent.com/Superdrizzle/alexa-home-media/main/agent/install.sh | sh
# or: sh install.sh v0.1.2 /config
```

Downloads the release tarball, backs up any existing install, copies
`custom_components/alexa_home_media` + Assist sentences, runs
`ha core restart` when available. Then configure via §3 link or
`install.py --skip-store`.

## 6. Decision tree (failures)

- `401/403` → token wrong/not admin. Human: new admin token (§1.1). Stop.
- No Echo entities from `alexa_devices` / `alexa_media` → neither
  Alexa integration is set up/logged in. Human step (§1.2). Stop; do not
  install around it.
- No public HTTPS `external_url` → stop unless `--allow-no-external`;
  playback will fail until public HTTPS is configured (Nabu Casa or a
  reverse proxy).
- `hacs/info` `unknown_command` → try `marketplace/info`; both fail →
  store not installed/loaded → §3 links, poll, re-run.
- HACS add returns `{}` but repo absent on re-list → add failed
  (known unreliable ack) → §3 link for human, `--poll-seconds`.
- Download ok, `status:"pending-restart"` → restart, poll `GET /api/`.
- Config flow `abort: already_configured` → already set up; verify §7.
- Config flow form `errors` → read them: `folder_not_found` (fix
  `--media-folder`), `external_url_invalid`, `no_entities`.
- Wrapper entities missing after create → wait 10s, re-list registry;
  still missing → HA logs (Settings → System → Logs), report verbatim.

## 7. Verification (all must pass before saying "working")

1. Registry has `media_player.*` with `platform: alexa_home_media`
   (one per Echo).
2. `GET /api/services` includes domain `alexa_home_media` with
   `play_by_name`, `announce`, `voice_command`.
3. Safe test (human-approved, audible):
   `POST /api/services/alexa_home_media/announce`
   `{"entity_id":"<wrapper>","message":"Alexa Home Media is installed."}`
4. Report: HA version, Echo entities, wrapper entities, external
   HTTPS ok?, exit code. Wrapper `index_ready` may be false briefly while
   the background scan builds the cache; `refresh_index` waits for it.
   Never report the token.

## Sources

- My links: https://www.hacs.dev/docs/use/my/ ·
  https://contributors.home-assistant.io/marketplace/guides/catalog/
- REST/websocket/auth: https://contributors.home-assistant.io/core/internals/rest-api/ ·
  https://contributors.home-assistant.io/core/internals/websocket-api/ ·
  https://contributors.home-assistant.io/core/internals/auth-api/
- HACS/Marketplace ws commands (source-derived, HACS 2.0.5):
  https://github.com/markusleben/ha-nova/blob/HEAD/skills/hacs/hacs-commands.md
- Config-flow REST (frontend-internal, corroborated):
  https://raw.githubusercontent.com/pando85/homelab/master/docs/troubleshooting/home-assistant-api-hacs-deploy.md
