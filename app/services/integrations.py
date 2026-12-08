"""Custom integrations and online plugins.

Everything here is plain Python (no Qt) so it can be tested and reused headless:

* ``INTEGRATION_TYPES`` describes, per type of integration, exactly which fields
  are needed to configure it (the form in the UI is generated from this).
* ``validate_integration`` checks a name and its configuration.
* ``IntegrationStore`` / ``InstalledPlugins`` persist the person's choices.
* ``sync_catalog`` publishes installed plugins and custom integrations into the
  shared ``CATALOG`` so the workflow canvas can use them as nodes.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ..data.integrations import CATALOG, ONLINE_PLUGINS, Integration


class IntegrationError(Exception):
    """Raised when an integration cannot be saved; ``errors`` maps field -> message."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(errors.values()))
        self.errors = errors


# --------------------------------------------------------------------- types
@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"            # text | password | select | multiline
    placeholder: str = ""
    options: tuple = ()           # for select
    required: bool = False
    url: bool = False             # must be an http(s) address
    json: bool = False            # must be a JSON object when filled in
    when: tuple | None = None     # (other_field_key, value): only used when it matches


@dataclass(frozen=True)
class IntegrationType:
    name: str
    category: str                 # marketplace filter group
    hint: str
    fields: tuple
    actions: tuple


_ENV = Field("environment", "Environment", "select", options=("Sandbox", "Live"))

INTEGRATION_TYPES: dict[str, IntegrationType] = {t.name: t for t in (
    IntegrationType(
        "MCP server", "Online apps",
        "Connect to a remote Model Context Protocol server. Its tools become workflow steps.",
        (
            Field("connection", "Connection", "select", options=("Server URL", "Tunnel")),
            Field("url", "Server URL", placeholder="https://example.com/mcp",
                  required=True, url=True, when=("connection", "Server URL")),
            Field("tunnel", "Tunnel name", placeholder="my-local-server",
                  required=True, when=("connection", "Tunnel")),
            Field("auth", "Authentication", "select",
                  options=("OAuth", "Bearer token", "API key", "None")),
            Field("scopes", "Default scopes (optional)", placeholder="read, write",
                  when=("auth", "OAuth")),
            Field("token", "Bearer token", "password", "Paste token",
                  required=True, when=("auth", "Bearer token")),
            Field("header_name", "Header name", placeholder="X-API-Key",
                  required=True, when=("auth", "API key")),
            Field("api_key", "API key", "password", "Paste key",
                  required=True, when=("auth", "API key")),
        ),
        ("Call tool", "List tools"),
    ),
    IntegrationType(
        "REST API", "APIs",
        "Call any online HTTP API with your own headers and sign-in details.",
        (
            Field("url", "Base URL", placeholder="https://api.example.com/v1",
                  required=True, url=True),
            Field("method", "Default method", "select",
                  options=("GET", "POST", "PUT", "PATCH", "DELETE")),
            Field("headers", "Headers (JSON, optional)", "multiline",
                  '{\n  "Content-Type": "application/json"\n}', json=True),
            Field("body", "Default request body (JSON, optional)", "multiline",
                  '{\n  "amount": 1000\n}', json=True),
            Field("auth", "Authentication", "select",
                  options=("None", "Bearer token", "Basic", "API key")),
            Field("token", "Bearer token", "password", "Paste token",
                  required=True, when=("auth", "Bearer token")),
            Field("username", "Username", required=True, when=("auth", "Basic")),
            Field("password", "Password", "password", required=True, when=("auth", "Basic")),
            Field("header_name", "Header name", placeholder="X-API-Key",
                  required=True, when=("auth", "API key")),
            Field("api_key", "API key", "password", "Paste key",
                  required=True, when=("auth", "API key")),
        ),
        ("Send request",),
    ),
    IntegrationType(
        "Webhook", "APIs",
        "Receive events from another system, or send events out to one.",
        (
            Field("direction", "Direction", "select",
                  options=("Incoming (trigger)", "Outgoing (action)")),
            Field("path", "Receiving path", placeholder="/hooks/orders",
                  required=True, when=("direction", "Incoming (trigger)")),
            Field("url", "Destination URL", placeholder="https://example.com/hooks/abc",
                  required=True, url=True, when=("direction", "Outgoing (action)")),
            Field("secret", "Signing secret (optional)", "password",
                  "Used to verify requests"),
        ),
        ("Send event",),
    ),
    IntegrationType(
        "OAuth app", "APIs",
        "Use your own OAuth client for an online service that is not listed.",
        (
            Field("client_id", "Client ID", required=True),
            Field("client_secret", "Client secret", "password", required=True),
            Field("auth_url", "Authorization URL", placeholder="https://example.com/oauth/authorize",
                  required=True, url=True),
            Field("token_url", "Token URL", placeholder="https://example.com/oauth/token",
                  required=True, url=True),
            Field("scopes", "Scopes (optional)", placeholder="read write"),
        ),
        ("Call API",),
    ),
    IntegrationType(
        "Database", "Databases",
        "Query a database from a workflow step.",
        (
            Field("engine", "Database engine", "select",
                  options=("PostgreSQL", "MySQL", "SQLite", "MongoDB", "Supabase", "Other")),
            Field("connection", "Connection string or file",
                  "password", "postgresql://user:password@host:5432/database", required=True),
            Field("access", "Access", "select", options=("Read only", "Read and write")),
        ),
        ("Run query",),
    ),
    IntegrationType(
        "Mobile money", "Mobile Money",
        "Collect and send money through a mobile wallet provider's API.",
        (
            _ENV,
            Field("url", "API base URL", placeholder="https://api.provider.example/v1",
                  required=True, url=True),
            Field("merchant_id", "Merchant or shortcode ID", required=True),
            Field("api_key", "API key", "password", required=True),
            Field("api_secret", "API secret (optional)", "password"),
            Field("callback_url", "Callback URL (optional)", placeholder="https://example.com/callback",
                  url=True),
        ),
        ("Collect payment", "Send money", "Check status"),
    ),
    IntegrationType(
        "Online banking", "Online Banking",
        "Read balances and move money through a bank or open-banking API.",
        (
            _ENV,
            Field("url", "API base URL", placeholder="https://api.bank.example/v1",
                  required=True, url=True),
            Field("client_id", "Client ID", required=True),
            Field("client_secret", "Client secret", "password", required=True),
            Field("account_number", "Account number (optional)"),
        ),
        ("Get balance", "List transactions", "Start transfer"),
    ),
)}

DEFAULT_TYPE = "MCP server"


def field_default(field: Field) -> str:
    return field.options[0] if field.kind == "select" and field.options else ""


def visible_fields(type_name: str, values: dict) -> list[Field]:
    """Fields of this type that apply given the values chosen so far."""
    spec = INTEGRATION_TYPES[type_name]
    by_key = {f.key: f for f in spec.fields}

    def current(key: str) -> str:
        if key in values and values[key] not in (None, ""):
            return str(values[key])
        return field_default(by_key[key]) if key in by_key else ""

    return [f for f in spec.fields if f.when is None or current(f.when[0]) == f.when[1]]


def clean_config(type_name: str, values: dict) -> dict:
    """Only the visible fields, trimmed; selects fall back to their first option."""
    out = {}
    for f in visible_fields(type_name, values):
        raw = values.get(f.key)
        text = ("" if raw is None else str(raw)).strip()
        if not text and f.kind == "select":
            text = field_default(f)
        if text or f.required:
            out[f.key] = text
    return out


def _valid_http_url(value: str) -> bool:
    try:
        parts = urlparse(value)
    except ValueError:
        return False
    if not parts.netloc or any(c.isspace() for c in value):
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and (parts.hostname or "") in {"localhost", "127.0.0.1"}


def validate_integration(type_name: str, name: str, values: dict,
                         other_names=()) -> dict[str, str]:
    """Return {field: message}; empty when everything is fine. Key 'name' is the name."""
    errors: dict[str, str] = {}
    if type_name not in INTEGRATION_TYPES:
        return {"type": "Choose a type of integration."}
    name = (name or "").strip()
    if not name:
        errors["name"] = "Enter a name for this integration."
    elif len(name) > 60:
        errors["name"] = "Use 60 characters or fewer."
    elif name.casefold() in {n.strip().casefold() for n in other_names}:
        errors["name"] = "An integration with this name already exists."
    for f in visible_fields(type_name, values):
        text = str(values.get(f.key) or "").strip()
        if f.required and not text:
            errors[f.key] = "This field is required."
        elif text and f.url and not _valid_http_url(text):
            errors[f.key] = "Enter a full https:// address."
        elif text and f.key == "path" and not text.startswith("/"):
            errors[f.key] = "The path must start with /."
        elif text and f.json:
            try:
                if not isinstance(json.loads(text), dict):
                    raise ValueError
            except ValueError:
                errors[f.key] = "Enter a valid JSON object."
    return errors


def is_trigger(type_name: str, config: dict) -> bool:
    return type_name == "Webhook" and config.get("direction", "").startswith("Incoming")


def actions_for(type_name: str, config: dict) -> tuple:
    if type_name == "Webhook":
        return ("Receive event",) if is_trigger(type_name, config) else ("Send event",)
    return INTEGRATION_TYPES[type_name].actions


def server_label(type_name: str, config: dict) -> str:
    """Short text describing where an integration lives."""
    for key in ("url", "auth_url"):
        if config.get(key):
            host = urlparse(config[key]).netloc
            return host or config[key]
    if config.get("tunnel"):
        return f"tunnel {config['tunnel']}"
    if config.get("path"):
        return f"receives at {config['path']}"
    if type_name == "Database":
        return config.get("engine", "Database")
    return type_name


# ------------------------------------------------------------------- storage
def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        # Keep an unreadable file instead of overwriting it with an empty list.
        try:
            path.replace(path.with_suffix(path.suffix + ".bak"))
        except OSError:
            pass
        return default


def migrate_record(record: dict) -> dict | None:
    """Convert a record saved by an older version into the current shape."""
    if not isinstance(record, dict) or not record.get("name"):
        return None
    if "type" in record and "config" in record:
        return record
    base = {"id": record.get("id") or "custom_" + uuid.uuid4().hex[:12],
            "name": str(record["name"]), "description": record.get("description", "")}
    if record.get("category") == "Databases":
        engine = record.get("database_type") or "Other"
        if engine == "Other database":
            engine = "Other"
        return {**base, "type": "Database", "config": {
            "engine": engine, "connection": record.get("database_url", ""),
            "access": "Read and write"}}
    category = record.get("category")
    kind = {"Mobile Money": "Mobile money", "Online Banking": "Online banking"}.get(category, "REST API")
    config = {"url": record.get("endpoint", "")}
    if kind == "REST API":
        config["method"] = record.get("method", "GET")
        auth = {"Basic authentication": "Basic"}.get(record.get("auth_type"), record.get("auth_type", "None"))
        config["auth"] = auth if auth in ("None", "Bearer token", "Basic", "API key") else "None"
        value = record.get("auth_value", "")
        if config["auth"] == "Bearer token":
            config["token"] = value
        elif config["auth"] == "API key":
            config.update(header_name="X-API-Key", api_key=value)
        elif config["auth"] == "Basic":
            user, _, password = value.partition(":")
            config.update(username=user, password=password)
        for key in ("headers", "body"):
            if record.get(key, "").strip():
                config[key] = record[key]
    else:
        config.update(environment="Live", merchant_id="", api_key=record.get("auth_value", ""))
    return {**base, "type": kind, "config": config}


class IntegrationStore:
    """Custom integrations saved as JSON."""

    def __init__(self, path: Path):
        self.path = Path(path)
        raw = _read_json(self.path, [])
        records = [migrate_record(r) for r in raw] if isinstance(raw, list) else []
        self._items: list[dict] = [r for r in records if r]
        if isinstance(raw, list) and raw and self._items != raw:
            self._save()

    def items(self) -> list[dict]:
        return [dict(i) for i in self._items]

    def get(self, integration_id: str) -> dict | None:
        found = next((i for i in self._items if i["id"] == integration_id), None)
        return dict(found) if found else None

    def _names(self, skip_id: str | None = None) -> list[str]:
        return [i["name"] for i in self._items if i["id"] != skip_id]

    def _save(self) -> None:
        _write_json(self.path, self._items)

    def add(self, name: str, type_name: str, description: str, values: dict,
            icon: str = "") -> dict:
        errors = validate_integration(type_name, name, values, self._names())
        if errors:
            raise IntegrationError(errors)
        record = {"id": "custom_" + uuid.uuid4().hex[:12], "name": name.strip(),
                  "type": type_name, "description": (description or "").strip(),
                  "config": clean_config(type_name, values), "icon": icon}
        self._items.append(record)
        self._save()
        return dict(record)

    def update(self, integration_id: str, name: str, type_name: str,
               description: str, values: dict, icon: str = "") -> dict:
        index = next((n for n, i in enumerate(self._items) if i["id"] == integration_id), None)
        if index is None:
            raise IntegrationError({"name": "This integration no longer exists."})
        errors = validate_integration(type_name, name, values, self._names(integration_id))
        if errors:
            raise IntegrationError(errors)
        record = {"id": integration_id, "name": name.strip(), "type": type_name,
                  "description": (description or "").strip(),
                  "config": clean_config(type_name, values), "icon": icon}
        self._items[index] = record
        self._save()
        return dict(record)

    def remove(self, integration_id: str) -> None:
        self._items = [i for i in self._items if i["id"] != integration_id]
        self._save()


class InstalledPlugins:
    """Which online plugins are switched on."""

    def __init__(self, path: Path):
        self.path = Path(path)
        raw = _read_json(self.path, [])
        known = {p.key for p in ONLINE_PLUGINS}
        self._keys: set[str] = {k for k in raw if isinstance(k, str) and k in known} \
            if isinstance(raw, list) else set()

    def keys(self) -> set[str]:
        return set(self._keys)

    def is_installed(self, key: str) -> bool:
        return key in self._keys

    def set_installed(self, key: str, installed: bool) -> None:
        if key not in {p.key for p in ONLINE_PLUGINS}:
            raise KeyError(key)
        (self._keys.add if installed else self._keys.discard)(key)
        _write_json(self.path, sorted(self._keys))


# ------------------------------------------------------------ catalog / nodes
_TILES = ("#2563eb", "#7c3aed", "#0891b2", "#059669", "#d97706", "#db2777", "#475569")


def tile_color(key: str) -> str:
    return _TILES[int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16) % len(_TILES)]


def monogram(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w]
    if len(words) > 1:
        return (words[0][0] + words[1][0]).upper()
    return (name.strip()[:2] or "?").upper()


def custom_as_integration(record: dict) -> Integration:
    config = record.get("config", {})
    type_name = record["type"]
    return Integration(
        record["id"], record["name"], "Custom",
        record.get("description") or f"{type_name} integration",
        tile_color(record["id"]), monogram(record["name"]),
        glyph="plug" if type_name == "MCP server" else "bolt",
        trigger=is_trigger(type_name, config),
        kind=type_name, url=server_label(type_name, config),
        actions=actions_for(type_name, config), dynamic=True,
        icon=record.get("icon", ""))


def plugin_as_integration(plugin) -> Integration:
    return Integration(
        plugin.key, plugin.name, "Online apps", plugin.desc, plugin.color,
        monogram(plugin.name), kind="Online app",
        url=urlparse(plugin.url).netloc or plugin.url,
        actions=plugin.actions, dynamic=True)


def sync_catalog(custom_records, installed_keys) -> None:
    """Make installed plugins and custom integrations available as workflow nodes."""
    for key in [k for k, item in CATALOG.items() if item.dynamic]:
        del CATALOG[key]
    for plugin in ONLINE_PLUGINS:
        if plugin.key in installed_keys:
            CATALOG[plugin.key] = plugin_as_integration(plugin)
    for record in custom_records:
        CATALOG[record["id"]] = custom_as_integration(record)
