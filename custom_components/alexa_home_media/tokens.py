"""Expiring HMAC-signed stream tokens. No Home Assistant imports."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path


class TokenError(ValueError):
    """Raised when a stream token is invalid or expired."""


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_path(relative_path: str, secret: str, ttl_seconds: int, now: float | None = None) -> str:
    """Return a token authorising exactly one relative media path until expiry."""
    if not secret:
        raise TokenError("empty signing secret")
    payload = {"p": relative_path, "exp": int((now or time.time()) + ttl_seconds)}
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def verify_token(token: str, secret: str, now: float | None = None) -> str:
    """Verify a token and return its relative path, or raise TokenError."""
    if not secret or not token or "." not in token:
        raise TokenError("malformed token")
    body, _, signature = token.partition(".")
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        supplied = _b64decode(signature)
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except Exception as err:  # noqa: BLE001 - any decode failure is a bad token
        raise TokenError("malformed token") from err
    if not hmac.compare_digest(expected, supplied):
        raise TokenError("bad signature")
    if int(payload.get("exp", 0)) < int(now or time.time()):
        raise TokenError("token expired")
    path = payload.get("p")
    if not isinstance(path, str) or not path:
        raise TokenError("token has no path")
    return path


def resolve_media_path(media_folder: str | Path, relative_path: str) -> Path:
    """Resolve a relative path inside the media folder, blocking traversal."""
    base = Path(media_folder).resolve()
    # Reject absolute paths and Windows drive/UNC forms outright.
    if Path(relative_path).is_absolute() or relative_path.startswith(("\\\\", "/")):
        raise TokenError("absolute paths are not allowed")
    candidate = (base / relative_path).resolve()
    if candidate != base and base not in candidate.parents:
        raise TokenError("path escapes the media folder")
    return candidate
