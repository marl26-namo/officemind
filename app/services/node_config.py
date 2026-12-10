"""Per-node settings stored inside the ``.flow`` file (``node["config"]``). Plain Python, no Qt.

Every node kind has a *profile* that decides which form the builder shows when the node is
clicked:

=============  ==========================================================================
profile        what the person configures
=============  ==========================================================================
integration    connection (from the integration type) + endpoints (HTTP requests)
database       connection + query step
http           one HTTP request (method, URL, auth, query, headers, body, options)
webhook        incoming path, methods, signature secret, response
schedule       interval / daily / weekly / monthly / cron, times, time zone
if             conditions joined with AND / OR
approval       approver agents (they forward to their owner employee), mode, timeout
agent          agent <-> owner employee matching and the rules for its activity
code           language and source
manual         optional sample input fields
=============  ==========================================================================

An *endpoint* is exactly an HTTP request spec, so the HTTP Request node and the endpoints of an
integration share one shape (see :func:`new_endpoint`).
"""
from __future__ import annotations

import copy
import json
import uuid
from urllib.parse import urlparse

from ..data import sample

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
AUTH_MODES = ("Inherit", "None", "Bearer token", "Basic", "API key")
BODY_MODES = ("None", "Fields", "Raw JSON", "Form")
FIELD_TYPES = ("text", "number", "boolean", "json")
OPERATORS = ("equals", "not equals", "contains", "does not contain", "starts with", "ends with",
             "greater than", "less than", "is empty", "is not empty", "is true", "is false")
NO_VALUE_OPS = ("is empty", "is not empty", "is true", "is false")
AGENT_ACTIONS = ("Act automatically", "Ask owner first", "Escalate to manager", "Skip")
APPROVAL_MODES = ("Any one approver", "All approvers", "In order (one after another)")
TIMEOUT_ACTIONS = ("Reject", "Approve", "Escalate to manager")
SCHEDULE_MODES = ("Every N minutes", "Every N hours", "Daily", "Weekly", "Monthly", "Cron expression")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

_TYPE_OF_KEY: dict[str, str] = {}   # nothing is preset; custom integrations carry their own type
_ENGINE: dict[str, str] = {}
ENDPOINT_TYPES = ("Mobile money", "Online banking", "REST API", "OAuth app", "MCP server", "Online app",
                  "AI provider", "Messaging channel", "Custom")

# Endpoints offered as one-click presets. Paths are relative to the integration base URL and
# are only starting points: every part stays editable.
_PRESETS = {
    "Mobile money": [
        ("Collect payment", "POST", "/collections/request",
         [("amount", "number", "{{amount}}"), ("currency", "text", "MWK"),
          ("msisdn", "text", "{{phone}}"), ("reference", "text", "{{reference}}")]),
        ("Send money", "POST", "/disbursements/transfer",
         [("amount", "number", "{{amount}}"), ("currency", "text", "MWK"),
          ("msisdn", "text", "{{phone}}"), ("reference", "text", "{{reference}}")]),
        ("Check status", "GET", "/transactions/{{reference}}", []),
        ("Refund", "POST", "/transactions/{{reference}}/refund", [("amount", "number", "{{amount}}")]),
    ],
    "Online banking": [
        ("Get balance", "GET", "/accounts/{{account}}/balance", []),
        ("List transactions", "GET", "/accounts/{{account}}/transactions", []),
        ("Start transfer", "POST", "/transfers",
         [("from", "text", "{{account}}"), ("to", "text", "{{beneficiary}}"),
          ("amount", "number", "{{amount}}"), ("narration", "text", "{{note}}")]),
    ],
    "REST API": [("Send request", "POST", "/", [])],
    "OAuth app": [("Call API", "GET", "/", [])],
    "MCP server": [("Call tool", "POST", "/tools/call", [("name", "text", ""), ("arguments", "json", "{}")])],
    "Online app": [("Call action", "POST", "/", [])],
    "AI provider": [("Generate text", "POST", "/chat/completions",
                     [("model", "text", ""), ("messages", "json", "[{\"role\": \"user\", \"content\": \"{{prompt}}\"}]")])],
    "Messaging channel": [("Send message", "POST", "/", [("to", "text", "{{to}}"), ("message", "text", "{{message}}")])],
    "Custom": [("Send request", "POST", "/", []), ("Run action", "POST", "/run", [])],
}
_PRESET_QUERY = {("Mobile money", "Check status"): [], ("Online banking", "List transactions"):
                 [("from", "{{from_date}}"), ("to", "{{to_date}}")]}


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


# ------------------------------------------------------------------ profiles
def integration_type(key: str) -> str:
    """The integration type behind a catalog key ('' for core nodes)."""
    from ..data.integrations import CATALOG
    if key in _TYPE_OF_KEY:
        return _TYPE_OF_KEY[key]
    item = CATALOG.get(key)
    if item is not None and item.dynamic:
        return item.kind or ""
    return ""


def profile_for(key: str) -> str:
    core = {"manual": "manual", "schedule": "schedule", "webhook": "webhook", "http": "http",
            "code": "code", "if": "if", "ai_agent": "agent", "approval": "approval"}
    if key in core:
        return core[key]
    kind = integration_type(key)
    if kind == "Database":
        return "database"
    return "integration" if kind else "manual"


def has_endpoints(key: str) -> bool:
    return integration_type(key) in ENDPOINT_TYPES


# ------------------------------------------------------------------ builders
def new_endpoint(name: str = "New endpoint", method: str = "GET", url: str = "",
                 body: list | None = None, query: list | None = None) -> dict:
    return {
        "id": _id("ep"), "name": name, "method": method, "url": url,
        "auth": {"mode": "Inherit", "token": "", "username": "", "password": "",
                 "header": "X-API-Key", "key": ""},
        "query": [{"key": k, "value": v} for k, v in (query or [])],
        "headers": [],
        "body_mode": "Fields" if body else "None",
        "body": [{"key": k, "type": t, "value": v} for k, t, v in (body or [])],
        "raw": "", "timeout": 30, "retries": 0, "success_codes": "200-299", "save_as": "",
    }


def preset_endpoints(key: str) -> list[tuple[str, str, str, list]]:
    return _PRESETS.get(integration_type(key), [])


def endpoint_from_preset(key: str, name: str) -> dict | None:
    for n, method, path, body in preset_endpoints(key):
        if n == name:
            return new_endpoint(n, method, path, body, _PRESET_QUERY.get((integration_type(key), n)))
    return None


def default_config(key: str, action: str = "") -> dict:
    p = profile_for(key)
    if p == "integration":
        cfg = {"connection_id": "", "endpoints": [], "active_endpoint": ""}
        if has_endpoints(key):
            names = [a for a in action_names(key)]
            wanted = [action] if action else names[:1]
            for name in wanted:
                ep = endpoint_from_preset(key, name) or new_endpoint(name)
                cfg["endpoints"].append(ep)
            if cfg["endpoints"]:
                cfg["active_endpoint"] = cfg["endpoints"][0]["id"]
        return cfg
    if p == "database":
        return {"connection_id": "", "operation": "Select", "query": "", "params": []}
    if p == "http":
        return new_endpoint("HTTP request")
    if p == "webhook":
        return {"path": "/hooks/" + uuid.uuid4().hex[:6], "methods": ["POST"], "secret": "",
                "respond": "Immediately", "response_code": 200}
    if p == "schedule":
        return {"mode": "Daily", "every": 1, "times": ["08:00"], "days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                "day_of_month": 1, "cron": "0 8 * * 1-5", "timezone": "Africa/Blantyre",
                "start": "", "end": "", "skip_if_running": True, "retry_failed": 0}
    if p == "if":
        return {"combine": "AND", "rules": [{"left": "", "op": "equals", "right": ""}]}
    if p == "approval":
        return {"approvers": [], "mode": APPROVAL_MODES[0], "message": "Please review and approve.",
                "timeout_hours": 24, "on_timeout": TIMEOUT_ACTIONS[0], "notify_via": "In app"}
    if p == "agent":
        return {"agent_id": "", "ai_provider_id": "", "rules": [], "scope": [],
                "approval_over": "", "log_activity": True, "routines": []}
    if p == "code":
        return {"language": "Python", "source": "# items = incoming data\nreturn items\n"}
    return {"sample": []}


def action_names(key: str) -> list[str]:
    from ..data.integrations import CATALOG
    item = CATALOG.get(key)
    if item is not None and item.actions:
        return list(item.actions)
    return [p[0] for p in preset_endpoints(key)]


def ensure_config(key: str, config: dict | None, action: str = "") -> dict:
    """Existing config with any missing defaults filled in (older flows had none)."""
    base = default_config(key, action)
    if not isinstance(config, dict) or not config:
        return base
    merged = copy.deepcopy(base)
    merged.update(copy.deepcopy(config))
    return merged


# ------------------------------------------------------------------ owners
def owner_of(agent_id: str) -> dict:
    """The employee an agent works for (every agent maps to exactly one)."""
    return sample.agent_employee(agent_id)


def manager_of(agent_id: str) -> dict:
    return sample.employee(owner_of(agent_id).get("manager_id", ""))


def describe_approver(agent_id: str) -> str:
    emp = owner_of(agent_id)
    return f"{sample.agent(agent_id).get('name', 'Agent')} → {emp.get('name', 'no owner')}" \
           + (f" ({emp['position']})" if emp.get("position") else "")


# ------------------------------------------------------------------ checks
def _valid_url(text: str, relative_ok: bool) -> bool:
    if relative_ok and text.startswith("/"):
        return True
    p = urlparse(text.replace("{{", "x").replace("}}", "x"))
    return bool(p.netloc) and p.scheme in ("http", "https") and not any(c.isspace() for c in text)


def endpoint_problems(ep: dict, relative_ok: bool) -> list[str]:
    out = []
    label = ep.get("name") or "Endpoint"
    url = (ep.get("url") or "").strip()
    if not url:
        out.append(f"{label}: enter a URL" + (" or path." if relative_ok else "."))
    elif not _valid_url(url, relative_ok):
        out.append(f"{label}: the URL must be a full https:// address" + (" or start with /." if relative_ok else "."))
    if ep.get("body_mode") == "Raw JSON" and (ep.get("raw") or "").strip():
        try:
            json.loads(ep["raw"])
        except ValueError:
            out.append(f"{label}: the raw body is not valid JSON.")
    for row in ep.get("body", []):
        if row.get("type") == "json" and (row.get("value") or "").strip():
            try:
                json.loads(row["value"])
            except ValueError:
                out.append(f"{label}: field '{row.get('key', '')}' is not valid JSON.")
    return out


def _has_connection(key: str, config: dict) -> bool:
    from ..data.integrations import CATALOG
    item = CATALOG.get(key)
    if item is not None and item.dynamic:            # custom integrations are saved on the Integrations page
        return True
    return bool(config.get("connection_id") or config.get("connection"))   # "connection": older inline settings


def problems(key: str, config: dict) -> list[str]:
    """Things still missing before the node can run (shown at the bottom of the panel)."""
    p = profile_for(key)
    out: list[str] = []
    if p == "http":
        out += endpoint_problems(config, relative_ok=False)
    elif p == "integration":
        if not _has_connection(key, config):
            out.append("Choose a connection.")
        if has_endpoints(key):
            if not config.get("endpoints"):
                out.append("Add at least one endpoint.")
            for ep in config.get("endpoints", []):
                out += endpoint_problems(ep, relative_ok=True)
    elif p == "database":
        if not _has_connection(key, config):
            out.append("Choose a connection.")
        if not (config.get("query") or "").strip():
            out.append("Enter the query to run.")
    elif p == "webhook":
        if not str(config.get("path", "")).startswith("/"):
            out.append("The receiving path must start with /.")
    elif p == "if":
        if not any((r.get("left") or "").strip() for r in config.get("rules", [])):
            out.append("Add at least one condition.")
    elif p == "approval":
        if not config.get("approvers"):
            out.append("Add at least one approver agent.")
    elif p == "agent":
        if not config.get("agent_id"):
            out.append("Choose the agent that acts for the owner employee.")
    elif p == "schedule":
        if config.get("mode") == "Cron expression" and len(str(config.get("cron", "")).split()) != 5:
            out.append("A cron expression has five parts, for example 0 8 * * 1-5.")
        if config.get("mode") in ("Daily", "Weekly", "Monthly") and not config.get("times"):
            out.append("Add at least one time of day.")
        if config.get("mode") == "Weekly" and not config.get("days"):
            out.append("Choose at least one weekday.")
    return out


def summary(key: str, config: dict) -> str:
    """Short text for the node's subtitle on the canvas."""
    p = profile_for(key)
    if p == "http":
        return f"{config.get('method', 'GET')} {config.get('url', '') or '…'}"[:28]
    if p == "integration":
        eps = config.get("endpoints", [])
        active = next((e for e in eps if e["id"] == config.get("active_endpoint")), eps[0] if eps else None)
        return active["name"] if active else ""
    if p == "schedule":
        m = config.get("mode", "")
        if m.startswith("Every"):
            return f"{m.replace('N', str(config.get('every', 1)))}"
        return m if m == "Cron expression" else f"{m} {', '.join(config.get('times', [])[:2])}".strip()
    if p == "if":
        return f"{len(config.get('rules', []))} condition(s)"
    if p == "approval":
        return f"{len(config.get('approvers', []))} approver(s)"
    if p == "agent" and config.get("agent_id"):
        return f"AI · {owner_of(config['agent_id']).get('position', 'Agent')}"
    return ""
