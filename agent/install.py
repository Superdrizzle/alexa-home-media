#!/usr/bin/env python3
"""Agent installer for Alexa Home Media (stdlib only, no pip installs).

Reads HA_URL / HA_TOKEN from the environment (never hardcode a token).
Drives Home Assistant + HACS/Marketplace over their APIs so a human only
has to: create a long-lived token, have Alexa Devices or Alexa Media
Player logged in, and have public HTTPS (Nabu Casa / reverse proxy) if
they want Echo audio fetching.

Exit codes (stable, for agents):
  0  installed + verified (or --dry-run plan printed)
  2  usage / missing env
  3  human prerequisite missing (no Alexa Devices / Alexa Media Player
     Echo entities, no external HTTPS, token rejected)
  4  store step needs a human tap (links printed; poll timed out)
  5  Home Assistant API error
  6  verification failed after install

Final stdout line is always a JSON status object. Logs go to stderr.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DOMAIN = "alexa_home_media"
REPO_OWNER = "Superdrizzle"
REPO_NAME = "alexa-home-media"
REPO_FULL = f"{REPO_OWNER}/{REPO_NAME}"
REPO_URL = f"https://github.com/{REPO_FULL}"
DEFAULT_VERSION = "v0.1.2"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_HUMAN = 3
EXIT_MANUAL = 4
EXIT_API = 5
EXIT_VERIFY = 6


# ---------------------------------------------------------------- pure bits

def normalize_ha_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


def build_url(base: str, path: str) -> str:
    return normalize_ha_url(base) + "/" + path.lstrip("/")


def my_links() -> dict:
    """My Home Assistant redirect links (verified formats, see AGENT_INSTALL)."""
    return {
        "add_hacs_repository": (
            "https://my.home-assistant.io/redirect/hacs_repository/"
            f"?owner={REPO_OWNER}&repository={REPO_NAME}&category=integration"
        ),
        "add_integration": (
            "https://my.home-assistant.io/redirect/config_flow_start/"
            f"?domain={DOMAIN}"
        ),
    }


def is_public_https_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname:
        return False
    host = parts.hostname.lower()
    if host in ("localhost",) or host.endswith((".local", ".lan", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return not (ip.is_private or ip.is_loopback or ip.is_link_local)


ALEXA_PLATFORMS = {"alexa_media", "alexa_devices"}


def filter_alexa_entities(registry_entries: list[dict]) -> list[str]:
    """Echo media_players from Alexa Devices or Alexa Media Player."""
    found = [
        e["entity_id"]
        for e in registry_entries
        if e.get("domain") == "media_player"
        and e.get("platform") in ALEXA_PLATFORMS
    ]
    return sorted(found)


def filter_wrapper_entities(registry_entries: list[dict]) -> list[str]:
    found = [
        e["entity_id"]
        for e in registry_entries
        if e.get("domain") == "media_player" and e.get("platform") == DOMAIN
    ]
    return sorted(found)


def find_repo_row(rows: list[dict], full_name: str = REPO_FULL) -> dict | None:
    for row in rows or []:
        if (row.get("full_name") or "").lower() == full_name.lower():
            return row
    return None


def flow_payload(entities, media_folder="/media", external_url="", room_names=""):
    return {
        "entities": list(entities),
        "media_folder": media_folder,
        "external_base_url": external_url or "",
        "room_names": room_names or "",
    }


def hacs_add_payload():
    return {
        "type": "hacs/repositories/add",
        "repository": REPO_URL,
        "category": "integration",
    }


def hacs_download_payload(repo_id, version=None):
    payload = {"type": "hacs/repository/download", "repository": str(repo_id)}
    if version:
        payload["version"] = version
    return payload


def marketplace_add_payload():
    # UNVERIFIED: a marketplace/repositories/add command name exists in
    # third-party code but its payload is not documented. We do not send
    # it; Marketplace custom-repo add is a human tap (link in status).
    return None


def marketplace_install_payload(repo_id):
    return {"type": "marketplace/repository/install", "repository": str(repo_id)}


def services_for_domain(services_response, domain=DOMAIN) -> list[str]:
    for entry in services_response or []:
        if entry.get("domain") == domain:
            return sorted((entry.get("services") or {}).keys())
    return []


# ------------------------------------------------------------------- client

class HAError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class HAClient:
    """REST + minimal websocket client, stdlib only."""

    def __init__(self, base_url, token, timeout=30, opener=None):
        self.base = normalize_ha_url(base_url)
        self.token = token
        self.timeout = timeout
        self._opener = opener or urllib.request.build_opener()
        self._ws = None
        self._ws_id = 0

    # REST ---------------------------------------------------------------
    def rest(self, method, path, body=None):
        req = urllib.request.Request(
            build_url(self.base, path),
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:500]
            raise HAError(f"{method} {path} -> HTTP {err.code}: {detail}", err.code)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise HAError(f"{method} {path} unreachable: {err}")

    # Websocket (minimal RFC6455 client) ---------------------------------
    def _ws_connect(self):
        parts = urllib.parse.urlparse(self.base)
        secure = parts.scheme == "https"
        host = parts.hostname
        port = parts.port or (443 if secure else 80)
        path = (parts.path or "") + "/api/websocket"
        sock = socket.create_connection((host, port), timeout=self.timeout)
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(handshake.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise HAError("websocket handshake closed")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        if b" 101" not in head.split(b"\r\n")[0]:
            raise HAError(f"websocket handshake failed: {head[:200]!r}")
        self._ws = sock
        self._ws_buf = rest
        # auth dance
        msg = self._ws_recv()
        if msg.get("type") == "auth_required":
            self._ws_send({"type": "auth", "access_token": self.token})
            msg = self._ws_recv()
        if msg.get("type") != "auth_ok":
            raise HAError(f"websocket auth failed: {msg.get('type')}", 401)

    def _ws_send(self, payload):
        data = json.dumps(payload).encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        if len(data) < 126:
            header.append(0x80 | len(data))
        elif len(data) < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", len(data))
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", len(data))
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self._ws.sendall(bytes(header) + mask + masked)

    def _ws_read_exact(self, count):
        while len(self._ws_buf) < count:
            chunk = self._ws.recv(65536)
            if not chunk:
                raise HAError("websocket closed")
            self._ws_buf += chunk
        out, self._ws_buf = self._ws_buf[:count], self._ws_buf[count:]
        return out

    def _ws_recv(self):
        payload = b""
        while True:
            first, second = self._ws_read_exact(2)
            fin, opcode = first & 0x80, first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._ws_read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._ws_read_exact(8))[0]
            if second & 0x80:
                mask = self._ws_read_exact(4)
            else:
                mask = None
            data = self._ws_read_exact(length) if length else b""
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 9:  # ping -> pong
                self._ws.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if opcode == 8:
                raise HAError("websocket closed by HA")
            payload += data
            if fin:
                return json.loads(payload.decode() or "{}")

    def ws(self, payload):
        if self._ws is None:
            self._ws_connect()
        self._ws_id += 1
        msg_id = self._ws_id
        self._ws_send({"id": msg_id, **payload})
        while True:
            msg = self._ws_recv()
            if msg.get("id") != msg_id:
                continue  # event / unrelated
            if msg.get("success"):
                return msg.get("result")
            error = msg.get("error") or {}
            raise HAError(
                f"ws {payload.get('type')} failed: "
                f"{error.get('code')}: {error.get('message')}"
            )

    def close_ws(self):
        if self._ws is not None:
            try:
                self._ws.close()
            except OSError:
                pass
            self._ws = None


# ------------------------------------------------------------------ install

def log(*args):
    print(*args, file=sys.stderr)


def wait_for_ha(client, seconds, status):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            client.rest("GET", "/api/")
            return True
        except HAError:
            time.sleep(3)
    return False


def restart_ha(client, args, status):
    if args.no_restart:
        status["restart"] = "skipped (--no-restart)"
        return True
    log("Restarting Home Assistant…")
    client.close_ws()
    try:
        client.rest("POST", "/api/services/homeassistant/restart", {})
    except HAError as err:
        # HA often drops the connection mid-restart; that is expected.
        log(f"restart call: {err}")
    time.sleep(5)
    ok = wait_for_ha(client, args.wait_seconds, status)
    status["restart"] = "ok" if ok else "timed out waiting for HA"
    return ok


def store_install(client, args, status):
    """HACS (pre-2026.11) or Marketplace (2026.11+) add + download.

    Returns True when the repo row shows installed, False when a human
    tap is needed (links already in status)."""
    for mode, info_cmd, list_cmd, add_payload, install_fn in (
        ("hacs", "hacs/info", "hacs/repositories/list",
         hacs_add_payload(), lambda rid: hacs_download_payload(rid, args.version)),
        ("marketplace", "marketplace/info", "marketplace/repositories/list",
         marketplace_add_payload(), marketplace_install_payload),
    ):
        try:
            info = client.ws({"type": info_cmd})
        except HAError as err:
            log(f"{info_cmd}: {err}")
            continue
        status["store"] = mode
        status["store_info"] = {
            k: (info or {}).get(k)
            for k in ("version", "disabled_reason", "github_connected")
            if (info or {}).get(k) is not None
        }
        if (info or {}).get("disabled_reason"):
            status["human_needed"] = (
                f"{mode} disabled: {info['disabled_reason']} — fix in HA UI "
                "(Settings > Marketplace/HACS), then re-run."
            )
            return False
        rows = client.ws({"type": list_cmd, "categories": ["integration"]}) or []
        row = find_repo_row(rows)
        if row is None and add_payload is None:
            status["human_needed"] = (
                "Marketplace custom-repository add is UI-only (unverified API). "
                "Tap the add-repository link, confirm, then re-run this script; "
                "it will install + configure from there."
            )
            return False
        if row is None:
            log(f"Adding custom repository via {add_payload['type']}…")
            try:
                client.ws(add_payload)
            except HAError as err:
                # HACS add is known to report failures unreliably; the
                # re-list below is the only trustworthy check.
                log(f"add returned: {err}")
            for _ in range(10):
                time.sleep(3)
                rows = client.ws({"type": list_cmd, "categories": ["integration"]}) or []
                row = find_repo_row(rows)
                if row:
                    break
        if row is None:
            status["human_needed"] = (
                "Tap the add-repository link, confirm, then re-run this script."
            )
            return False
        status["repository"] = {
            k: row.get(k) for k in ("id", "full_name", "installed", "status")
        }
        if row.get("installed"):
            return True
        log(f"Downloading via {mode}…")
        client.ws(install_fn(row["id"]))
        rows = client.ws({"type": list_cmd, "categories": ["integration"]}) or []
        row = find_repo_row(rows) or row
        status["repository"] = {
            k: row.get(k) for k in ("id", "full_name", "installed", "status")
        }
        return bool(row.get("installed"))
    status["human_needed"] = (
        "No HACS/Marketplace websocket API answered. Tap the links, "
        "download, restart, then re-run this script."
    )
    return False


def run(args) -> tuple[int, dict]:
    status = {"ok": False, "domain": DOMAIN, "links": my_links(), "steps": []}
    ha_url = normalize_ha_url(args.ha_url or os.environ.get("HA_URL", ""))
    token = os.environ.get("HA_TOKEN", "")
    if args.dry_run and not (ha_url and token):
        status.update(ok=True, dry_run=True, plan=[
            "GET /api/config (version, external_url)",
            "ws config/entity_registry/list -> Alexa Devices/Media Echo entities",
            "ws hacs/repositories/add + hacs/repository/download "
            "(or marketplace/* on HA 2026.11+)",
            "POST /api/services/homeassistant/restart, poll /api/",
            "POST /api/config/config_entries/flow {handler: alexa_home_media}",
            "POST flow/<id> {entities, media_folder, external_base_url, room_names}",
            "verify wrapper entities + alexa_home_media services",
        ])
        return EXIT_OK, status
    if not ha_url or not token:
        status["error"] = "Set HA_URL and HA_TOKEN (long-lived token) in env."
        return EXIT_USAGE, status

    client = HAClient(ha_url, token)
    try:
        config = client.rest("GET", "/api/config")
    except HAError as err:
        status["error"] = str(err)
        return (EXIT_HUMAN if err.status in (401, 403) else EXIT_API), status
    status["ha_version"] = config.get("version")
    external = args.external_url or config.get("external_url") or ""
    status["external_url"] = external or None
    status["external_https_ok"] = is_public_https_url(external)
    status["steps"].append("ha_reachable")

    try:
        registry = client.ws({"type": "config/entity_registry/list"}) or []
    except HAError as err:
        status["error"] = str(err)
        return EXIT_API, status
    echoes = (
        [e.strip() for e in args.entities.split(",") if e.strip()]
        if args.entities else filter_alexa_entities(registry)
    )
    status["echo_entities"] = echoes
    if not echoes:
        status["human_needed"] = (
            "No Alexa Devices or Alexa Media Player Echo entities found. Human: "
            "set up one of those integrations first, confirm media_player Echo "
            "entities exist."
        )
        return EXIT_HUMAN, status
    status["steps"].append("echoes_found")
    if not status["external_https_ok"] and not args.allow_no_external:
        status["human_needed"] = (
            "No public HTTPS external URL (Nabu Casa). Echo audio fetching "
            "needs it. Enable remote access or pass --external-url / "
            "--allow-no-external to install anyway."
        )
        return EXIT_HUMAN, status

    if args.dry_run:
        status.update(ok=True, dry_run=True)
        return EXIT_OK, status

    entries = client.rest("GET", "/api/config/config_entries/entry") or []
    already = [e for e in entries if e.get("domain") == DOMAIN]
    if not already and not args.skip_store:
        try:
            installed = store_install(client, args, status)
        except HAError as err:
            status["error"] = str(err)
            return EXIT_API, status
        if not installed:
            # Poll briefly in case the human taps the link right away.
            deadline = time.time() + args.poll_seconds
            while time.time() < deadline and not installed:
                time.sleep(5)
                try:
                    installed = store_install(client, args, status)
                except HAError:
                    pass
            if not installed:
                return EXIT_MANUAL, status
        status["steps"].append("store_installed")
        if not restart_ha(client, args, status):
            return EXIT_API, status
        status["steps"].append("restarted")
        registry = client.ws({"type": "config/entity_registry/list"}) or []

    entries = client.rest("GET", "/api/config/config_entries/entry") or []
    already = [e for e in entries if e.get("domain") == DOMAIN]
    if not already:
        log("Starting config flow…")
        try:
            flow = client.rest(
                "POST", "/api/config/config_entries/flow", {"handler": DOMAIN}
            )
            if flow.get("type") == "form":
                flow = client.rest(
                    "POST",
                    f"/api/config/config_entries/flow/{flow['flow_id']}",
                    flow_payload(echoes, args.media_folder, external, args.room_names),
                )
        except HAError as err:
            status["error"] = str(err)
            status["human_needed"] = (
                "Config flow API failed (integration files may need a restart). "
                "Tap the add-integration link or re-run after restart."
            )
            return EXIT_MANUAL, status
        status["flow_result"] = flow.get("type")
        if flow.get("type") not in ("create_entry",):
            status["flow"] = flow
            if flow.get("reason") == "already_configured":
                pass
            else:
                return EXIT_VERIFY, status
        status["steps"].append("config_entry_created")
        time.sleep(3)

    registry = client.ws({"type": "config/entity_registry/list"}) or []
    wrappers = filter_wrapper_entities(registry)
    services = services_for_domain(client.rest("GET", "/api/services"))
    status["wrapper_entities"] = wrappers
    status["services"] = services
    if not wrappers or "play_by_name" not in services:
        status["error"] = "Wrapper entities/services not found after setup."
        return EXIT_VERIFY, status
    status["steps"].append("verified")

    if args.test_announce:
        client.rest(
            "POST", f"/api/services/{DOMAIN}/announce",
            {"entity_id": wrappers[0],
             "message": "Alexa Home Media is installed."},
        )
        status["steps"].append("test_announce_sent")

    status["ok"] = True
    return EXIT_OK, status
    # unreachable


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ha-url", default="", help="default: $HA_URL")
    parser.add_argument("--media-folder", default="/media")
    parser.add_argument("--external-url", default="")
    parser.add_argument("--entities", default="", help="comma list; default: all Alexa Echos")
    parser.add_argument("--room-names", default="", help="entity_id=room lines")
    parser.add_argument("--version", default=DEFAULT_VERSION,
                        help="HACS download version tag (blank = latest)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-store", action="store_true",
                        help="files already installed; only configure/verify")
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--allow-no-external", action="store_true")
    parser.add_argument("--test-announce", action="store_true",
                        help="speak a test announcement on the first Echo")
    parser.add_argument("--wait-seconds", type=int, default=180)
    parser.add_argument("--poll-seconds", type=int, default=0,
                        help="wait this long for a human store tap, polling")
    args = parser.parse_args(argv)
    if args.version == "":
        args.version = None
    try:
        code, status = run(args)
    except HAError as err:
        code, status = EXIT_API, {"ok": False, "error": str(err), "links": my_links()}
    print(json.dumps(status, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
