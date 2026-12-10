"""Shared helpers for the operations layer: hashing, redaction and secret checks."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

SECRET_KEY_NAMES = {
    "password", "passwd", "secret", "token", "api_key", "apikey", "api_secret",
    "client_secret", "access_token", "refresh_token", "private_key", "authorization",
    "auth_value", "connection_string",
}
_MASK = "******"


class OpsError(Exception):
    """Base error for the operations layer."""


class SecretInPayload(OpsError):
    """A payload carried a credential. Agents never receive or forward secrets."""


class NotConfigured(OpsError):
    """A live transport or probe was not supplied. Nothing is sent."""


def now(clock=None) -> datetime:
    return clock() if clock else datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def canonical(value) -> str:
    """Stable JSON text for hashing the exact operation payload."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _path_text(path: str, key) -> str:
    return f"{path}.{key}" if path else str(key)


def find_secret(value, path: str = "") -> str:
    """Return the path of the first credential-looking key, or ''."""
    if isinstance(value, dict):
        for key, item in value.items():
            name = str(key).strip().lower()
            if name in SECRET_KEY_NAMES and item not in (None, "", [], {}):
                return _path_text(path, key)
            found = find_secret(item, _path_text(path, key))
            if found:
                return found
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found = find_secret(item, f"{path}[{index}]" if path else f"[{index}]")
            if found:
                return found
    elif isinstance(value, str) and value.startswith("-----BEGIN "):
        return path or "value"
    return ""


def assert_no_secrets(value, what: str = "payload") -> None:
    """Refuse to pass a secret to an agent, a signature service or a stored draft."""
    path = find_secret(value)
    if path:
        raise SecretInPayload(f"{what} contains a credential at '{path}'. Use a saved connection.")


def redact(value):
    """A copy with credential-looking values masked, for logs and audit evidence."""
    if isinstance(value, dict):
        return {k: (_MASK if str(k).strip().lower() in SECRET_KEY_NAMES and v else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str) and value.startswith("-----BEGIN "):
        return _MASK
    return value
