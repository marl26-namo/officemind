"""Custom integrations and online apps.

Everything here is plain Python (no Qt) so it can be tested and reused headless:

* ``INTEGRATION_TYPES`` describes, per type of integration, exactly which fields
  are needed to configure it (the form in the UI is generated from this).
* ``validate_integration`` checks a name and its configuration.
* ``IntegrationStore`` / ``InstalledPlugins`` persist the person's choices, as a plain
  JSON file or, inside a workspace, as an encrypted file (``WorkspaceJson``).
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
from .workspace import WorkspaceError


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
# Every type ends with this, so any service-specific setting can still be stored.
_EXTRA = Field("extra", "Extra settings (JSON, optional)", "multiline",
               '{\n  "tenant_id": "abc",\n  "region": "eu"\n}', json=True)

_AUTH_OPTIONS = ("None", "Bearer token", "Basic", "API key")


def _google_fields(extra=()) -> tuple:
    """Sign-in fields shared by the Google integrations (OAuth with a desktop client)."""
    return (
        Field("client_id", "Google client ID",
              placeholder="…apps.googleusercontent.com"),
        Field("client_secret", "Google client secret", "password"),
        Field("sign_in", "Sign in with Google", "signin"),
        Field("token", "Access token (filled by the button)", "password"),
        Field("refresh_token", "Refresh token (filled by the button)", "password"),
        *extra, _EXTRA,
    )


def _auth_fields(options=_AUTH_OPTIONS) -> tuple:
    out = [Field("auth", "Authentication", "select", options=options)]
    if "Bearer token" in options:
        out.append(Field("token", "Bearer token", "password", "Paste token",
                         required=True, when=("auth", "Bearer token")))
    if "Basic" in options:
        out += [Field("username", "Username", required=True, when=("auth", "Basic")),
                Field("password", "Password", "password", required=True, when=("auth", "Basic"))]
    if "API key" in options:
        out += [Field("header_name", "Header name", placeholder="X-API-Key",
                      required=True, when=("auth", "API key")),
                Field("api_key", "API key", "password", "Paste key",
                      required=True, when=("auth", "API key"))]
    return tuple(out)


INTEGRATION_TYPES: dict[str, IntegrationType] = {t.name: t for t in (
    IntegrationType(
        "MCP server", "Online apps",
        "Connect to a remote Model Context Protocol server. Its tools become workflow "
        "steps. For Google Sheets, start from the preset and sign in with Google.",
        (
            Field("connection", "Connection", "select", options=("Server URL", "Tunnel")),
            Field("url", "Server URL", placeholder="https://example.com/mcp",
                  required=True, url=True, when=("connection", "Server URL")),
            Field("tunnel", "Tunnel name", placeholder="my-local-server",
                  required=True, when=("connection", "Tunnel")),
            Field("auth", "Authentication", "select",
                  options=("OAuth", "Bearer token", "API key", "None")),
            Field("scopes", "Default scopes (optional)",
                  placeholder="https://www.googleapis.com/auth/spreadsheets",
                  when=("auth", "OAuth")),
            Field("client_id", "Google client ID (for Google servers)",
                  placeholder="…apps.googleusercontent.com", when=("auth", "OAuth")),
            Field("client_secret", "Google client secret", "password",
                  when=("auth", "OAuth")),
            Field("sign_in", "Sign in with Google", "signin", when=("auth", "OAuth")),
            Field("token", "Access token", "password", "Paste token, or sign in above",
                  when=(("auth", "OAuth"), ("auth", "Bearer token"))),
            Field("refresh_token", "Refresh token (filled by the button)", "password",
                  when=("auth", "OAuth")),
            Field("header_name", "Header name", placeholder="X-API-Key",
                  required=True, when=("auth", "API key")),
            Field("api_key", "API key", "password", "Paste key",
                  required=True, when=("auth", "API key")),
            _EXTRA,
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
            _EXTRA,
        ),
        ("Send request",),
    ),
    IntegrationType(
        "Sage Intacct", "Accounting",
        "Use the Sage Intacct XML API from one gateway: sign in, read, query, and run "
        "create, update, delete, lookup or any object-specific function.",
        (
            _ENV,
            Field("url", "Web services endpoint",
                  placeholder="https://api.intacct.com/ia/xml/xmlgw.phtml",
                  required=True, url=True),
            Field("company_id", "Company ID", required=True),
            Field("user_id", "User ID", required=True),
            Field("password", "Password", "password", required=True),
            Field("sender_id", "Sender ID", placeholder="Your sender ID", required=True),
            Field("sender_password", "Sender password", "password", required=True),
            _EXTRA,
        ),
        ("Test sign-in", "Read records", "Run a query", "Send function"),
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
            _EXTRA,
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
            _EXTRA,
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
            _EXTRA,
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
            _EXTRA,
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
            _EXTRA,
        ),
        ("Get balance", "List transactions", "Start transfer"),
    ),
    IntegrationType(
        "AI provider", "AI",
        "Any AI model service with an HTTP API: Claude, ChatGPT / OpenAI, Groq, Gemini, "
        "NVIDIA, Ollama, OpenRouter, Mistral, DeepSeek or your own server. Paste the base "
        "address or the full request address; fields the service needs in its own way "
        "(temperature, reasoning_effort) go in the extra request body. Agents and the "
        "assistant use it for replies.",
        (
            Field("api_format", "API style", "select",
                  options=("OpenAI-compatible", "Anthropic Messages", "Google Gemini", "Ollama")),
            Field("url", "Base URL", placeholder="https://api.openai.com/v1",
                  required=True, url=True),
            Field("model", "Model name", placeholder="e.g. gpt-4o, claude-sonnet-4-5, llama-3.3-70b",
                  required=True),
            Field("api_key", "API key", "password", "Paste key (leave empty for local models)"),
            Field("api_version", "API version (optional)", placeholder="2023-06-01",
                  when=("api_format", "Anthropic Messages")),
            Field("system_prompt", "System prompt (optional)", "multiline"),
            Field("max_tokens", "Max reply tokens (optional)", placeholder="1024"),
            Field("headers", "Extra headers (JSON, optional)", "multiline",
                  '{\n  "X-Org": "my-org"\n}', json=True),
            Field("body", "Extra request body (JSON, optional)", "multiline",
                  '{\n  "temperature": 1,\n  "top_p": 1,\n  "reasoning_effort": "high"\n}',
                  json=True),
            _EXTRA,
        ),
        ("Generate text",),
    ),
    IntegrationType(
        "Messaging channel", "Messaging",
        "WhatsApp, SMS, Telegram, Slack, email gateways or any chat service with an API.",
        (
            Field("service", "Service name", placeholder="WhatsApp, Telegram, SMS gateway…",
                  required=True),
            Field("direction", "Direction", "select",
                  options=("Outgoing (action)", "Incoming (trigger)", "Both")),
            Field("url", "Send URL", placeholder="https://graph.facebook.com/v20.0/<id>/messages",
                  url=True),
            Field("method", "Send method", "select", options=("POST", "PUT", "PATCH", "GET")),
            Field("sender_id", "Sender / phone number ID (optional)"),
            Field("body", "Message body template (JSON, optional)", "multiline",
                  '{\n  "to": "{{to}}",\n  "text": "{{message}}"\n}', json=True),
            Field("path", "Receiving path", placeholder="/hooks/messages",
                  when=("direction", "Incoming (trigger)")),
            Field("verify_token", "Verify token (optional)", "password"),
            Field("secret", "Signing / app secret (optional)", "password"),
            Field("headers", "Headers (JSON, optional)", "multiline",
                  '{\n  "Content-Type": "application/json"\n}', json=True),
        ) + _auth_fields() + (_EXTRA,),
        ("Send message", "Receive message"),
    ),
    IntegrationType(
        "Google Sheets", "Online apps",
        "Read and write rows of a Google Sheet. Sign in with Google once, then test a "
        "range or add a row. No token to copy.",
        (
            Field("url", "Spreadsheet link or ID", required=True,
                  placeholder="https://docs.google.com/spreadsheets/d/abc123…"),
            Field("client_id", "Google client ID", required=True,
                  placeholder="…apps.googleusercontent.com"),
            Field("client_secret", "Google client secret", "password"),
            Field("sign_in", "Sign in with Google", "signin"),
            Field("token", "Access token (filled by the button)", "password"),
            Field("refresh_token", "Refresh token (filled by the button)", "password"),
            _EXTRA,
        ),
        ("Read a range", "Add a row", "List the tabs"),
    ),
    IntegrationType(
        "Gmail", "Email",
        "Send, read and search email in a Gmail account. Sign in with Google once, then "
        "choose this connection in a Gmail workflow step.",
        _google_fields((Field("email", "Account email (optional)"),)),
        ("Send email", "Read emails", "Search emails"),
    ),
    IntegrationType(
        "Google Calendar", "Calendar",
        "Create, update, delete and list events in a Google Calendar. Sign in with Google once.",
        _google_fields((Field("calendar_id", "Default calendar", placeholder="primary"),)),
        ("Create event", "Update event", "Delete event", "List events"),
    ),
    IntegrationType(
        "Google Drive", "Files",
        "Upload, download and search files in Google Drive. Sign in with Google once.",
        _google_fields(),
        ("Upload file", "Download file", "Search files"),
    ),
    IntegrationType(
        "Telegram", "Messaging",
        "Send messages with a Telegram bot. Create the bot in Telegram with BotFather, "
        "then paste its token.",
        (
            Field("bot_token", "Bot token", "password", "123456:ABC-DEF…", required=True),
            Field("chat_id", "Default chat ID (optional)", placeholder="123456789"),
            _EXTRA,
        ),
        ("Send message", "Get updates"),
    ),
    IntegrationType(
        "Slack", "Messaging",
        "Post messages and read channels with a Slack bot. Add the bot token from "
        "your Slack app, then invite the bot to the channels it works in.",
        (
            Field("token", "Bot token", "password", "xoxb-…", required=True),
            Field("default_channel", "Default channel (optional)", placeholder="#general"),
            _EXTRA,
        ),
        ("Send message", "List channels"),
    ),
    IntegrationType(
        "GitHub", "APIs",
        "Create and read issues with a GitHub personal access token.",
        (
            Field("token", "Personal access token", "password", "ghp_…", required=True),
            Field("owner", "Default owner (optional)", placeholder="octocat"),
            Field("repo", "Default repository (optional)", placeholder="hello-world"),
            _EXTRA,
        ),
        ("Create issue", "List issues", "Comment on an issue"),
    ),
    IntegrationType(
        "Notion", "APIs",
        "Create pages, query databases and search with a Notion integration token. "
        "Share the pages or database with the integration first.",
        (
            Field("token", "Integration token", "password", "secret_…", required=True),
            _EXTRA,
        ),
        ("Create page", "Query database", "Search"),
    ),
    IntegrationType(
        "Custom", "Custom",
        "Anything else: describe it with a URL, sign-in details and your own fields.",
        (
            Field("service", "What is it? (optional)", placeholder="CRM, ERP, payroll, IoT…"),
            Field("url", "Address / base URL", placeholder="https://example.com/api", url=True),
            Field("method", "Default method", "select",
                  options=("GET", "POST", "PUT", "PATCH", "DELETE")),
        ) + _auth_fields() + (
            Field("headers", "Headers (JSON, optional)", "multiline", json=True),
            Field("body", "Default body (JSON, optional)", "multiline", json=True),
            _EXTRA,
        ),
        ("Send request", "Run action"),
    ),
)}

DEFAULT_TYPE = "Custom"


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

    def applies(field: Field) -> bool:
        if field.when is None:
            return True
        # One pair, or a tuple of pairs: the field shows when any pair matches.
        pairs = (field.when,) if isinstance(field.when[0], str) else tuple(field.when)
        return any(current(key) == value for key, value in pairs)

    return [f for f in spec.fields if applies(f)]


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


def _valid_sheet_link(value: str) -> bool:
    """A full Google Sheets link, or just the spreadsheet ID."""
    text = (value or "").strip()
    if not text:
        return False
    if "://" not in text:
        return all(c.isalnum() or c in "-_" for c in text)
    if not _valid_http_url(text):
        return False
    return urlparse(text).hostname in {"docs.google.com", "sheets.google.com",
                                       "sheets.googleapis.com"}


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
    if type_name == "Google Sheets":
        link = str(values.get("url") or "").strip()
        if link and not _valid_sheet_link(link):
            errors["url"] = "Paste the sheet link, or only the spreadsheet ID."
    if type_name == "Messaging channel":
        direction = str(values.get("direction") or "Outgoing (action)")
        if direction != "Incoming (trigger)" and not str(values.get("url") or "").strip():
            errors["url"] = "Enter the address messages are sent to."
        if direction == "Incoming (trigger)" and not str(values.get("path") or "").strip():
            errors["path"] = "This field is required."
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
    direction = config.get("direction", "")
    if type_name == "Webhook":
        return direction.startswith("Incoming")
    return type_name == "Messaging channel" and direction.startswith("Incoming")


def actions_for(type_name: str, config: dict) -> tuple:
    if type_name == "Webhook":
        return ("Receive event",) if is_trigger(type_name, config) else ("Send event",)
    if type_name == "Messaging channel":
        direction = config.get("direction", "")
        if direction.startswith("Incoming"):
            return ("Receive message",)
        if direction.startswith("Outgoing"):
            return ("Send message",)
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
    if config.get("service"):
        return config["service"]
    if type_name == "AI provider" and config.get("model"):
        return config["model"]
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


class JsonFile:
    """A plain JSON file on disk (used by tests and outside a workspace)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self, default):
        return _read_json(self.path, default)

    def write(self, data) -> None:
        _write_json(self.path, data)


class WorkspaceJson:
    """A JSON document stored encrypted inside the organisation workspace.

    Connection details, including database passwords, therefore live in the workspace
    folder, are covered by its password, and travel with its backup.
    """

    def __init__(self, workspace, relative: str):
        self.workspace, self.relative = workspace, relative
        self.path = workspace.path / relative

    def read(self, default):
        try:
            return self.workspace.read_json(self.relative, default)
        except WorkspaceError:
            # Keep an unreadable file instead of overwriting it with an empty list.
            try:
                self.path.replace(self.path.with_suffix(self.path.suffix + ".bak"))
            except OSError:
                pass
            return default

    def write(self, data) -> None:
        self.workspace.write_json(self.relative, data)


def _as_file(source):
    return source if hasattr(source, "read") and hasattr(source, "write") else JsonFile(source)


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

    def __init__(self, path):
        self.file = _as_file(path)
        self.path = getattr(self.file, "path", None)
        raw = self.file.read([])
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
        self.file.write(self._items)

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

    def __init__(self, path):
        self.file = _as_file(path)
        self.path = getattr(self.file, "path", None)
        raw = self.file.read([])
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
        self.file.write(sorted(self._keys))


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
        glyph={"MCP server": "plug", "AI provider": "bot", "Messaging channel": "send",
               "Google Sheets": "table"}.get(type_name, "bolt"),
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


# Nodes that come from the project's own channels (Settings -> Channels). They exist only
# while the channel is ready, and each action runs through that channel with no extra key.
CHANNEL_NODE_KEYS = ("project_email", "project_whatsapp")


def channel_nodes(config) -> list[Integration]:
    """Workflow nodes for a ready mailbox and a ready WhatsApp number."""
    out: list[Integration] = []
    can_send = bool(config is not None and getattr(config, "can_send_email", False))
    can_read = bool(config is not None and getattr(config, "can_receive_email", False))
    if can_send and can_read:
        name = getattr(config, "mail_provider", "") or "Project mailbox"
        actions = ("Send email", "Read mailbox") if can_send else ("Read mailbox",)
        out.append(Integration(
            "project_email", name, "Custom",
            "Send and read mail from the project mailbox",
            "#60a5fa", "", glyph="mail", trigger=False, outputs=("",),
            kind="Project email", url=getattr(config, "imap_user", "") or name,
            actions=actions, dynamic=True))
    if getattr(config, "can_use_whatsapp", False) or getattr(config, "can_use_custom_messaging", False):
        name = "WhatsApp" if getattr(config, "can_use_whatsapp", False) else "Messages"
        out.append(Integration(
            "project_whatsapp", name, "Custom",
            "Send a message through the project's messaging channel",
            "#34d399", "", glyph="send", trigger=False, outputs=("",),
            kind="Project messaging", url=getattr(config, "whatsapp_phone_id", "") or name,
            actions=("Send message",), dynamic=True))
    return out


def sync_catalog(custom_records, installed_keys, channel_config=None) -> None:
    """Make installed plugins, custom integrations and ready channels workflow nodes."""
    for key in [k for k, item in CATALOG.items() if item.dynamic]:
        del CATALOG[key]
    for plugin in ONLINE_PLUGINS:
        if plugin.key in installed_keys:
            CATALOG[plugin.key] = plugin_as_integration(plugin)
    for record in custom_records:
        CATALOG[record["id"]] = custom_as_integration(record)
    from . import ai
    from ..agents import channels
    ai.register_providers(custom_records)
    channels.register_messaging(custom_records)          # first: a custom chat channel counts
    for node in channel_nodes(channel_config):
        CATALOG[node.key] = node
