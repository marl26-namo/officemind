"""Connector framework: declared capabilities, permissions and read/write limits.

A connector is an approved way to reach a system the organisation already uses. It
declares what it can do (capabilities), the scopes a person must grant (permissions)
and how much it may change (limits). It never holds business records.

``kind_for_type`` maps the integration types that already exist in OfficeMind onto the
operations kinds, so the workflow canvas and this layer stay compatible.

Plain Python, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlparse

from .base import OpsError, NotConfigured, iso, now, redact
from .store import OpsStore, new_id

KINDS = (
    "HTTP API", "MCP server", "Database", "Files and workbooks", "Messaging",
    "Payments", "AI provider", "Desktop automation", "Browser automation",
)

KIND_FOR_TYPE = {
    "REST API": "HTTP API", "Sage Intacct": "HTTP API",
    "OAuth app": "HTTP API", "Webhook": "HTTP API",
    "Custom": "HTTP API", "Online app": "HTTP API",
    "Google Sheets": "HTTP API",
    "MCP server": "MCP server", "Database": "Database",
    "Mobile money": "Payments", "Online banking": "Payments",
    "Messaging channel": "Messaging", "AI provider": "AI provider",
}

_REQUIRED_CONFIG = {
    "HTTP API": ("url",),
    "MCP server": ("url",),
    "Database": ("connection",),
    "Files and workbooks": ("root",),
    "Messaging": (),
    "Payments": (),
    "AI provider": ("url", "model"),
    "Desktop automation": ("application",),
    "Browser automation": ("profile",),
}

_URL_KINDS = ("HTTP API", "MCP server", "AI provider")


class ConnectorError(OpsError):
    pass


class ConnectorNotFound(ConnectorError):
    pass


class CapabilityDenied(ConnectorError):
    pass


class LimitExceeded(ConnectorError):
    pass


class VerificationFailed(ConnectorError):
    pass


@dataclass(frozen=True)
class Capability:
    name: str
    operation: str
    access: str                 # "read" or "write"
    approval: bool = False      # a write always needs the native system's authorization

    def as_dict(self) -> dict:
        return {"name": self.name, "operation": self.operation,
                "access": self.access, "approval": self.approval}


@dataclass(frozen=True)
class Permission:
    scope: str
    description: str


@dataclass(frozen=True)
class Limits:
    max_writes_per_hour: int = 30
    max_writes_per_day: int = 200
    max_payload_bytes: int = 64_000

    def as_dict(self) -> dict:
        return {"max_writes_per_hour": self.max_writes_per_hour,
                "max_writes_per_day": self.max_writes_per_day,
                "max_payload_bytes": self.max_payload_bytes}


@dataclass(frozen=True)
class ConnectorSpec:
    kind: str
    description: str
    permissions: tuple[Permission, ...]
    capabilities: tuple[Capability, ...]
    limits: Limits
    channel: str                # https | file | mcp | automation

    def capability(self, operation: str) -> Capability | None:
        return next((c for c in self.capabilities if c.operation == operation), None)

    def scope_for(self, access: str) -> str:
        wanted = [p.scope for p in self.permissions if p.scope.endswith(":" + access)]
        return wanted[0] if wanted else ""


def _caps(*items) -> tuple[Capability, ...]:
    return tuple(items)


_SPECS: dict[str, ConnectorSpec] = {
    "HTTP API": ConnectorSpec(
        "HTTP API", "Call an approved HTTP API with its saved connection.",
        (Permission("api:read", "Read from the API"),
         Permission("api:write", "Change data through the API")),
        _caps(Capability("Read endpoint", "api.read", "read"),
              Capability("Send request", "api.write", "write", True)),
        Limits(), "https"),
    "MCP server": ConnectorSpec(
        "MCP server", "Call the declared tools of a Model Context Protocol service.",
        (Permission("mcp:read", "List tools and read results"),
         Permission("mcp:write", "Call a tool that changes data")),
        _caps(Capability("List tools", "mcp.tools.list", "read"),
              Capability("Call tool", "mcp.tool.call", "write", True)),
        Limits(max_writes_per_hour=60), "mcp"),
    "Database": ConnectorSpec(
        "Database", "Run a declared read or write query against an existing database.",
        (Permission("db:read", "Run read queries"),
         Permission("db:write", "Run queries that change data")),
        _caps(Capability("Run read query", "db.query.read", "read"),
              Capability("Run write query", "db.query.write", "write", True)),
        Limits(max_writes_per_hour=20, max_writes_per_day=100), "https"),
    "Files and workbooks": ConnectorSpec(
        "Files and workbooks", "Read or update permitted files and workbooks in place.",
        (Permission("files:read", "Read files and workbooks"),
         Permission("files:write", "Write to files and workbooks")),
        _caps(Capability("Read file", "files.read", "read"),
              Capability("List folder", "files.list", "read"),
              Capability("Write file", "files.write", "write", True)),
        Limits(max_writes_per_hour=50, max_payload_bytes=2_000_000), "file"),
    "Messaging": ConnectorSpec(
        "Messaging", "Send a message through an approved channel.",
        (Permission("messages:send", "Send messages"),
         Permission("messages:read", "Read incoming messages")),
        _caps(Capability("Send message", "messages.send", "write", True),
              Capability("Read messages", "messages.read", "read")),
        Limits(max_writes_per_hour=60), "https"),
    "Payments": ConnectorSpec(
        "Payments", "Read balances and prepare payments in the finance system.",
        (Permission("payments:read", "Read balances and transactions"),
         Permission("payments:write", "Initiate a payment or transfer")),
        _caps(Capability("Get balance", "payments.balance.read", "read"),
              Capability("List transactions", "payments.transactions.read", "read"),
              Capability("Collect payment", "payments.collect", "write", True),
              Capability("Send money", "payments.send", "write", True)),
        Limits(max_writes_per_hour=10, max_writes_per_day=50, max_payload_bytes=16_000), "https"),
    "AI provider": ConnectorSpec(
        "AI provider", "Use an approved AI model for text.",
        (Permission("ai:read", "Generate text with the model"),),
        _caps(Capability("Generate text", "ai.generate", "read")),
        Limits(max_writes_per_hour=0, max_writes_per_day=0, max_payload_bytes=32_000), "https"),
    "Desktop automation": ConnectorSpec(
        "Desktop automation", "Permitted automation of an approved desktop application.",
        (Permission("desktop:read", "Read the screen of the application"),
         Permission("desktop:input", "Click and type in the application")),
        _caps(Capability("Read screen", "desktop.screen.read", "read"),
              Capability("Click and type", "desktop.input", "write", True)),
        Limits(max_writes_per_hour=120, max_writes_per_day=600), "automation"),
    "Browser automation": ConnectorSpec(
        "Browser automation", "Permitted automation of an approved web application session.",
        (Permission("browser:read", "Read the current page"),
         Permission("browser:act", "Fill and submit a form")),
        _caps(Capability("Read page", "browser.page.read", "read"),
              Capability("Fill and submit form", "browser.form.submit", "write", True)),
        Limits(max_writes_per_hour=60, max_writes_per_day=300), "automation"),
}


def authorization_mode(kind: str) -> str:
    """Where the employee signs in or approves for this kind of system."""
    return {
        "HTTP API": "OAuth or the provider's own login",
        "MCP server": "MCP server's own login",
        "Database": "Database account, read-only where possible",
        "Files and workbooks": "Windows or file-share account",
        "Messaging": "Messaging provider's own login",
        "Payments": "Bank or wallet login and approval",
        "AI provider": "Provider API key, held in the connection vault",
        "Desktop automation": "The application's own login",
        "Browser automation": "The website's own login and approval",
    }.get(kind, "The system's own login")


def kinds() -> tuple[str, ...]:
    return KINDS


def spec_for_kind(kind: str) -> ConnectorSpec:
    spec = _SPECS.get(kind)
    if spec is None:
        raise ConnectorError(f"Unknown connector kind '{kind}'.")
    return spec


def kind_for_type(type_name: str) -> str:
    """The operations kind for an existing OfficeMind integration type."""
    if type_name in KIND_FOR_TYPE:
        return KIND_FOR_TYPE[type_name]
    raise ConnectorError(f"Integration type '{type_name}' has no operations kind.")


def _valid_url(value: str) -> bool:
    try:
        parts = urlparse(value)
    except ValueError:
        return False
    if parts.scheme == "https" and parts.netloc:
        return True
    return (parts.scheme == "http" and (parts.hostname or "") in {"localhost", "127.0.0.1"})


# Non-secret routing fields that can be copied from an existing integration record.
_ROUTE_FIELDS = ("url", "model", "engine", "tunnel", "path")


def config_from_integration(record: dict) -> dict:
    """Routing settings of an existing integration, without any credential."""
    source = record.get("config") or {}
    return {key: source[key] for key in _ROUTE_FIELDS if source.get(key)}


LIMIT_BOUNDS = {
    "max_writes_per_hour": (0, 100_000),
    "max_writes_per_day": (0, 1_000_000),
    "max_payload_bytes": (1, 50_000_000),
}


def limit_values(value, base: "Limits | None" = None) -> tuple[dict | None, list[str]]:
    """One path for write limits: a Limits value, a full or partial mapping, or None.

    A partial mapping keeps the other limits from ``base``. The result is a plain
    mapping ready for JSON, or None and a clear list of problems. Strings, nulls,
    booleans, floats, unknown keys and out-of-range numbers are rejected; they are
    never silently converted.
    """
    defaults = (base or Limits()).as_dict()
    if value is None:
        return dict(defaults), []
    if isinstance(value, Limits):
        return value.as_dict(), []
    if not isinstance(value, dict):
        return None, ["Write limits must be a Limits value or a mapping of numbers."]
    problems: list[str] = []
    unknown = sorted(str(key) for key in value if key not in LIMIT_BOUNDS)
    if unknown:
        problems.append(f"Unknown limit: {', '.join(unknown)}.")
    merged = dict(defaults)
    for key, raw in value.items():
        if key not in LIMIT_BOUNDS:
            continue
        low, high = LIMIT_BOUNDS[key]
        if isinstance(raw, bool) or not isinstance(raw, int):
            problems.append(f"Limit '{key}' must be a whole number.")
        elif not low <= raw <= high:
            problems.append(f"Limit '{key}' must be between {low} and {high}.")
        else:
            merged[key] = raw
    return (None if problems else merged), problems


def as_limits(value, base: "Limits | None" = None) -> Limits | None:
    """Normalize limits, or raise ConnectorError with the reason."""
    values, problems = limit_values(value, base)
    if problems:
        raise ConnectorError(" ".join(problems))
    return Limits(**values) if values is not None else None


def validate_connector(name: str, kind: str, config: dict, granted, limits=None,
                       other_names=()) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not isinstance(name, str):
        errors["name"] = "Enter a name for this connector."
        name = ""
    name = name.strip()
    if not name:
        errors["name"] = "Enter a name for this connector."
    elif len(name) > 60:
        errors["name"] = "Use 60 characters or fewer."
    elif name.casefold() in {n.strip().casefold() for n in other_names}:
        errors["name"] = "A connector with this name already exists."
    if kind not in KINDS:
        errors["kind"] = "Choose a connector kind."
        return errors
    spec = spec_for_kind(kind)
    if not isinstance(config, dict):
        errors["config"] = "Connector settings must be an object."
        config = {}
    for key in _REQUIRED_CONFIG[kind]:
        if not str(config.get(key) or "").strip():
            errors[f"config.{key}"] = "This setting is required."
    if kind in _URL_KINDS and config.get("url") and not _valid_url(str(config["url"])):
        errors["config.url"] = "Enter a full https:// address."
    if not isinstance(granted, (list, tuple, set)):
        errors["granted"] = "Permissions must be a list of scope names."
        granted = []
    granted = list(granted)
    known = {p.scope for p in spec.permissions}
    bad = [str(s) for s in granted if not isinstance(s, str) or s not in known]
    if bad:
        errors["granted"] = f"Unknown permission: {', '.join(bad)}."
    _, problems = limit_values(limits)
    if problems:
        errors["limits"] = " ".join(problems)
    return errors


class ConnectorRegistry:
    """Saved connectors and their governed invocation."""

    def __init__(self, store: OpsStore, transport=None, clock=None, allow_network: bool = False):
        self.store, self.transport, self.clock = store, transport, clock
        self.allow_network = allow_network

    # ---- records
    def list(self) -> list[dict]:
        return sorted(self.store.connectors.list(), key=lambda r: r.get("name", "").casefold())

    def get(self, connector_id: str) -> dict | None:
        return self.store.connectors.get(connector_id)

    def _require(self, connector_id: str) -> dict:
        record = self.get(connector_id)
        if record is None:
            raise ConnectorNotFound(f"Connector '{connector_id}' was not found.")
        return record

    def _names(self, skip: str = "") -> list[str]:
        return [r["name"] for r in self.list() if r["id"] != skip]

    def add(self, name: str, kind: str, config: dict, granted=None, limits: Limits | None = None,
            description: str = "", connection_id: str = "",
            source_integration: str = "") -> dict:
        errors = validate_connector(name, kind, config, granted, limits, self._names())
        if errors:
            raise ConnectorError("; ".join(errors.values()))
        spec = spec_for_kind(kind)
        limits = as_limits(limits, spec.limits)
        record = {
            "id": new_id("conn"), "name": name.strip(), "kind": kind,
            "description": (description or spec.description).strip(),
            "config": dict(config or {}), "granted": sorted(set(granted or [])),
            "limits": (limits or spec.limits).as_dict(),
            "status": "not tested", "tested": "", "last_error": "",
            "connection_id": connection_id, "source_integration": source_integration,
        }
        return self.store.connectors.put(record)

    def add_from_integration(self, record: dict, granted=None) -> dict:
        """Register an existing OfficeMind integration as a governed connector.

        Only routing fields are copied; credentials stay in the connection vault and
        the new connector starts with read access only.
        """
        kind = kind_for_type(record.get("type", "Custom"))
        if granted is None:
            granted = [spec_for_kind(kind).scope_for("read")]
        return self.add(record.get("name", ""), kind, config_from_integration(record),
                        granted=granted, description=record.get("description", ""),
                        connection_id=record.get("id", ""),
                        source_integration=record.get("id", ""))

    UPDATABLE = ("name", "kind", "config", "granted", "limits", "description",
                 "connection_id", "source_integration")

    def update(self, connector_id: str, **changes) -> dict:
        record = self._require(connector_id)
        unknown = sorted(set(changes) - set(self.UPDATABLE))
        if unknown:
            raise ConnectorError(f"Unknown connector field: {', '.join(unknown)}.")
        merged = {**record, **changes}
        current = as_limits(record.get("limits"))
        limits, problems = limit_values(merged.get("limits"), current)
        errors = validate_connector(
            merged.get("name", ""), merged.get("kind", ""), merged.get("config", {}),
            merged.get("granted", []), limits, self._names(connector_id))
        if problems:
            errors["limits"] = " ".join(problems)
        if errors:
            raise ConnectorError("; ".join(errors.values()))
        merged["limits"] = limits
        for key in ("id", "status", "tested"):
            merged[key] = record.get(key, merged.get(key))
        return self.store.connectors.put(merged)

    def remove(self, connector_id: str) -> None:
        self._require(connector_id)
        self.store.connectors.delete(connector_id)

    def spec(self, connector_id: str) -> ConnectorSpec:
        return spec_for_kind(self._require(connector_id)["kind"])

    def capabilities(self, connector_id: str) -> list[dict]:
        record = self._require(connector_id)
        granted = set(record.get("granted") or [])
        return [{**c.as_dict(), "granted": self._scope(record, c) in granted}
                for c in spec_for_kind(record["kind"]).capabilities]

    @staticmethod
    def _scope(record: dict, capability: Capability) -> str:
        return spec_for_kind(record["kind"]).scope_for(capability.access)

    # ---- tests
    def test(self, connector_id: str, probe=None) -> dict:
        """Check that the connector can be reached. A mock probe is never production."""
        record = self._require(connector_id)
        try:
            if probe is not None:
                outcome = probe(dict(record))
            elif self.allow_network and self.transport is not None:
                outcome = self._network_probe(record)
            else:
                raise NotConfigured(
                    "No live connection test is configured. Inject a probe to test this connector.")
            ok = bool(outcome.get("ok"))
            detail = str(outcome.get("detail") or "")
        except NotConfigured as exc:
            ok, detail = False, str(exc)
        except Exception as exc:                              # noqa: BLE001 - reported, not raised
            ok, detail = False, f"{exc.__class__.__name__}: {exc}"
        record = self._require(connector_id)
        record.update(status="connected" if ok else "failed", tested=iso(now(self.clock)),
                      last_error="" if ok else detail[:500])
        saved = self.store.connectors.put(record)
        return {"ok": ok, "detail": detail[:500], "connector": saved["id"],
                "status": saved["status"], "tested": saved["tested"]}

    def _network_probe(self, record: dict) -> dict:
        config = record.get("config") or {}
        url = config.get("url") or ""
        if not url:
            return {"ok": False, "detail": "No URL is set."}
        result = self.transport({"method": "GET", "url": url, "headers": {}, "body": None, "timeout": 10})
        status = getattr(result, "status", 0) or 0
        return {"ok": 200 <= status < 400, "detail": f"HTTP {status}"}

    # ---- governed invocation
    def find_capability(self, connector_id: str, operation: str) -> Capability:
        spec = self.spec(connector_id)
        capability = spec.capability(operation)
        if capability is None:
            raise CapabilityDenied(f"This connector does not declare the operation '{operation}'.")
        return capability

    def check(self, connector_id: str, operation: str, payload) -> dict:
        """Validate capability, permission, payload size and write rate before any call."""
        record = self._require(connector_id)
        capability = self.find_capability(connector_id, operation)
        scope = spec_for_kind(record["kind"]).scope_for(capability.access)
        if scope not in set(record.get("granted") or []):
            raise CapabilityDenied(f"The permission '{scope}' is not granted to this connector.")
        from .base import canonical, assert_no_secrets
        assert_no_secrets(payload)
        size = len(canonical(payload).encode("utf-8"))
        if size > int(record["limits"].get("max_payload_bytes", 0)):
            raise LimitExceeded(f"The payload is {size} bytes; the limit is "
                                f"{record['limits']['max_payload_bytes']}.")
        if capability.access == "write":
            self._check_rate(record)
        return {"capability": capability.as_dict(), "scope": scope, "payload_bytes": size}

    def invoke(self, connector_id: str, operation: str, payload, transport=None):
        """Call a connector through its transport, after the governed checks."""
        self.check(connector_id, operation, payload)
        caller = transport or self.transport
        if caller is None:
            raise NotConfigured(
                "No live transport is configured. OfficeMind did not contact this system.")
        record = self._require(connector_id)
        call = {"method": "POST", "operation": operation, "payload": payload,
                "connector": {"id": record["id"], "name": record["name"], "kind": record["kind"]}}
        result = caller(call)
        capability = self.find_capability(connector_id, operation)
        if capability.access == "write":
            self._count_write(record)
        return result

    # ---- write limits
    def _sync(self, connector_id: str) -> dict:
        found = next((r for r in self.store.sync.list() if r.get("connector") == connector_id), None)
        return found or {"id": "sync_" + connector_id, "connector": connector_id,
                         "hour": "", "hour_count": 0, "day": "", "day_count": 0}

    def _check_rate(self, record: dict) -> None:
        counter = self._sync(record["id"])
        current = now(self.clock)
        hour = current.strftime("%Y-%m-%dT%H")
        day = current.strftime("%Y-%m-%d")
        limits = record.get("limits", {})
        if counter.get("hour") == hour and counter.get("hour_count", 0) >= int(limits.get("max_writes_per_hour", 0)):
            raise LimitExceeded("This connector reached its write limit for this hour.")
        if counter.get("day") == day and counter.get("day_count", 0) >= int(limits.get("max_writes_per_day", 0)):
            raise LimitExceeded("This connector reached its write limit for today.")

    def _count_write(self, record: dict) -> None:
        counter = self._sync(record["id"])
        current = now(self.clock)
        hour, day = current.strftime("%Y-%m-%dT%H"), current.strftime("%Y-%m-%d")
        same_hour = counter.get("hour") == hour
        same_day = counter.get("day") == day
        counter["hour"] = hour
        counter["hour_count"] = counter.get("hour_count", 0) + 1 if same_hour else 1
        counter["day"] = day
        counter["day_count"] = counter.get("day_count", 0) + 1 if same_day else 1
        counter["updated"] = iso(current)
        self.store.sync.put(counter)

    # ---- result verification
    @staticmethod
    def verify_result(operation: str, result, expectations: dict | None = None) -> dict:
        """Check the system's answer matches what the operation promised."""
        expectations = expectations or {}
        problems: list[str] = []
        status = getattr(result, "status", None)
        if status is None and isinstance(result, dict):
            status = result.get("status") or result.get("status_code")
        wanted = expectations.get("status")
        if wanted is not None and status is not None and int(status) != int(wanted):
            problems.append(f"Expected status {wanted}, got {status}.")
        body = getattr(result, "body", None)
        if body is None and isinstance(result, dict):
            body = result.get("body", result.get("result"))
        for field_name in expectations.get("fields") or []:
            if isinstance(body, dict) and field_name not in body:
                problems.append(f"The answer has no '{field_name}'.")
        if expectations.get("expected") is not None and body != expectations["expected"]:
            problems.append("The answer does not match the expected value.")
        if problems:
            raise VerificationFailed(" ".join(problems))
        return {"verified": True, "status": status, "checked": iso(now()),
                "evidence": redact({"status": status, "body": body})}
