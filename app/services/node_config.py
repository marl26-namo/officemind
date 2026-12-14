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
task           one office step in plain words (no system call), done by the agent
code           language and source
manual         optional sample input fields
=============  ==========================================================================

An *endpoint* is exactly an HTTP request spec, so the HTTP Request node and the endpoints of an
integration share one shape (see :func:`new_endpoint`).
"""
from __future__ import annotations

import copy
import json
import re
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
SCHEDULE_MODES = ("Every N minutes", "Every N hours", "Daily", "Weekly", "Monthly", "Cron expression", "Document calendar")
WORD_ACTIONS = ("Create document", "Read text", "Replace text", "Copy to folder")
PDF_ACTIONS = ("Create PDF", "Read text", "Add page", "Copy to folder")
EXCEL_ACTIONS = ("Create sheet", "Read rows", "Append rows", "Update cells", "Copy to folder")
DATA_ACTIONS = ("Read rows", "Insert row", "Update rows", "Delete rows", "Custom SQL")
DOCUMENT_ACTIONS = {"word": WORD_ACTIONS, "pdf": PDF_ACTIONS, "excel": EXCEL_ACTIONS}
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


def _integration_for(key: str):
    """The Phase 3 integration for a node key (imported late, to avoid a cycle)."""
    try:
        from ..automation.integrations import default_registry
    except Exception:                      # the framework must not block a form
        return None
    return default_registry().get(key)


def _node_spec(key: str):
    """The Phase 2 catalog record for a node kind (imported late, to avoid a cycle)."""
    try:
        from ..automation.nodes.catalog import spec_for
    except Exception:                      # the automation package must not block a form
        return None
    return spec_for(key)


def profile_for(key: str) -> str:
    if _integration_for(key) is not None:
        return "integration_action"
    if _node_spec(key) is not None:
        return str(key)
    core = {"manual": "manual", "schedule": "schedule", "webhook": "webhook", "http": "http",
            "email_trigger": "email_trigger", "db_event": "db_event", "file_event": "file_event",
            "code": "code", "if": "if", "ai_agent": "agent", "approval": "approval",
            "task": "task", "email_send": "email", "email_read": "mailbox",
            "doc_word": "word", "doc_pdf": "pdf", "doc_excel": "excel", "db_data": "data"}
    if key in core:
        return core[key]
    kind = integration_type(key)
    if kind == "Database":
        return "database"
    if kind == "Project email":
        return "channel_email"
    if kind == "Project messaging":
        return "channel_message"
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
    integration = _integration_for(key)
    if integration is not None:
        actions = integration.actions()
        chosen = integration.action(action) if action else (actions[0] if actions else None)
        inputs = {f.key: f.default for f in chosen.inputs} if chosen else {}
        return {"connection_id": "", "action": chosen.key if chosen else "",
                "inputs": inputs}
    spec = _node_spec(key)
    if spec is not None:
        from ..automation.nodes.catalog import defaults_for
        return defaults_for(key)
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
    if p == "email_trigger":
        return {"folder": "INBOX", "from_contains": "", "subject_contains": "",
                "has_attachment": False, "unread_only": True, "mark_read": True,
                "limit": 10, "save_as": "mail"}
    if p == "db_event":
        return {"database": "data/officemind.db", "table": "", "event": "New row",
                "key_column": "id", "watch_column": "", "where": "",
                "poll_seconds": 30, "query": "", "limit": 100, "save_as": "rows"}
    if p == "file_event":
        return {"folder": "documents", "pattern": "*", "events": "New file",
                "poll_seconds": 15, "save_as": "file"}
    if p == "schedule":
        return {"mode": "Daily", "every": 1, "times": ["08:00"], "days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                "day_of_month": 1, "cron": "0 8 * * 1-5", "timezone": "Africa/Blantyre",
                "start": "", "end": "", "skip_if_running": True, "retry_failed": 0}
    if p == "if":
        return {"combine": "AND", "rules": [{"left": "", "op": "equals", "right": ""}]}
    if p == "approval":
        return {"approvers": [], "mode": APPROVAL_MODES[0], "message": "Please review and approve.",
                "timeout_hours": 24, "on_timeout": TIMEOUT_ACTIONS[0], "notify_via": "In app",
                "answer_url": "http://127.0.0.1:8765"}
    if p == "agent":
        return {"agent_id": "", "ai_provider_id": "", "rules": [], "scope": [],
                "approval_over": "", "log_activity": True, "routines": [],
                "instruction": "", "use_tools": False, "save_as": ""}
    if p == "task":
        return {"instruction": "", "save_as": ""}
    if p == "code":
        return {"language": "Python", "source": "# items = incoming data\nreturn items\n"}
    if p == "email":
        return {"to": "", "subject": "", "body": "", "attachments": [],
                "attach_created": True, "save_as": "mail_result"}
    if p == "mailbox":
        return {"folder": "INBOX", "unread_only": True, "mark_read": True, "limit": 10,
                "save_as": "mail"}
    if p == "channel_email":
        return {"action": action if action in ("Send email", "Read mailbox") else "Send email",
                "to": "", "subject": "", "body": "", "attachments": [],
                "attach_created": True,
                "save_as": "mail_result", "folder": "INBOX",
                "unread_only": True, "mark_read": True, "limit": 10}
    if p == "channel_message":
        return {"to": "", "message": "", "save_as": "message_result"}
    if p in ("word", "pdf", "excel"):
        suffix = {"word": "reports/report.docx", "pdf": "reports/report.pdf",
                  "excel": "reports/sheet.xlsx"}[p]
        return {"action": DOCUMENT_ACTIONS[p][0], "path": suffix, "title": "",
                "paragraphs": "", "table_headers": "", "table_rows": "",
                "find": "", "replace": "", "source": "", "destination": "",
                "sheet": "Sheet1", "headers": "", "rows": "", "limit": 100, "cells": [],
                "save_as": "document" if p != "excel" else "sheet"}
    if p == "data":
        return {"api_url": ""}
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


def role_folder(agent_id: str) -> str:
    """The documents folder of the job held by the agent's employee.

    The Secretary's agent saves under ``documents/secretary/``. A file a document node
    makes with a plain name goes there, and an email step looks for it there. The AI
    puts reports in ``documents/secretary/reports/``.
    """
    position = str(owner_of(agent_id).get("position") or sample.agent(agent_id).get("role")
                   or "agent").strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "_", position).strip("_") or "agent"
    return cleaned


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
    elif p == "email_trigger":
        if not str(config.get("folder", "")).strip():
            out.append("Enter the mailbox folder to listen to, usually INBOX.")
    elif p == "db_event":
        if not str(config.get("database") or "").strip():
            out.append("Enter the database file, for example data/officemind.db.")
        if not (str(config.get("table") or "").strip()
                or str(config.get("query") or "").strip()):
            out.append("Enter the table to watch (or a SELECT query).")
        if str(config.get("event") or "") in ("Updated row", "Column changes") \
                and not str(config.get("watch_column") or "").strip():
            out.append("Enter the changed-time column, for example updated_at.")
    elif p == "file_event":
        if not str(config.get("folder") or "").strip():
            out.append("Enter the folder to watch.")
    elif p == "if":
        if not any((r.get("left") or "").strip() for r in config.get("rules", [])):
            out.append("Add at least one condition.")
    elif p == "approval":
        if not config.get("approvers"):
            out.append("Add at least one approver agent.")
        answer = str(config.get("answer_url") or "").strip()
        if answer and not answer.lower().startswith(("http://", "https://")):
            out.append("The answer link must start with http:// or https://.")
    elif p == "agent":
        if not config.get("agent_id"):
            out.append("Choose the agent that acts for the owner employee.")
    elif p == "task":
        if not (config.get("instruction") or "").strip():
            out.append("Write what to do in this step.")
    elif p == "mailbox":
        if not str(config.get("folder", "")).strip():
            out.append("Enter the mailbox folder to read, usually INBOX.")
        try:
            if int(config.get("limit", 10)) < 1:
                out.append("Read at least one message.")
        except (TypeError, ValueError):
            out.append("The number of messages must be a whole number.")
    elif p == "email":
        # No "to" is fine: the app writes to the employee the agent works for.
        if not str(config.get("body", "")).strip():
            out.append("Enter the message body.")
    elif p == "channel_email":
        if str(config.get("action", "")).startswith("Read"):
            if not str(config.get("folder", "")).strip():
                out.append("Enter the mailbox folder to read, usually INBOX.")
        else:
            if not str(config.get("body", "")).strip():
                out.append("Enter the message body.")
    elif p == "channel_message":
        if not str(config.get("to", "")).strip():
            out.append("Enter the phone number or contact to message.")
        if not str(config.get("message", "")).strip():
            out.append("Enter the message text.")
    elif p in ("word", "pdf", "excel"):
        action = str(config.get("action", ""))
        if action == "Copy to folder":
            if not str(config.get("source", "")).strip():
                out.append("Enter the file to copy.")
            if not str(config.get("destination", "")).strip():
                out.append("Enter the folder and name for the copy, for example archive/report.docx.")
        elif not str(config.get("path", "")).strip():
            out.append("Enter the file name, for example reports/report.docx.")
        if action == "Replace text" and not str(config.get("find", "")).strip():
            out.append("Enter the text to replace.")
        if action == "Update cells" and not config.get("cells"):
            out.append("Add at least one cell to update, for example B4.")
    elif p == "data":
        if not str(config.get("api_url") or "").lower().startswith("https://"):
            out.append("Enter the https:// API address.")
    elif p == "schedule":
        if config.get("mode") == "Cron expression" and len(str(config.get("cron", "")).split()) != 5:
            out.append("A cron expression has five parts, for example 0 8 * * 1-5.")
        if config.get("mode") in ("Daily", "Weekly", "Monthly") and not config.get("times"):
            out.append("Add at least one time of day.")
        if config.get("mode") == "Weekly" and not config.get("days"):
            out.append("Choose at least one weekday.")
    elif p == "integration_action":
        integration = _integration_for(key)
        if integration is None:
            out.append(f"'{key}' is not an installed integration.")
        else:
            action = integration.action(config.get("action") or "")
            if action is None:
                out.append(f"Choose an action for {integration.name}.")
            else:
                values = config.get("inputs") or {}
                for field in action.inputs:
                    value = values.get(field.key, field.default)
                    if field.required and (value in (None, "") or
                                           (isinstance(value, str) and not value.strip())):
                        out.append(f"{field.label} is needed for {action.name}.")
            if not str(config.get("connection_id") or "").strip():
                out.append(f"Choose a connection for {integration.name}.")
    elif p == "email_trigger":
        out += problems("email_read", config)
    elif p == "db_event":
        if not str(config.get("database") or "").strip():
            out.append("Enter the database file, for example data/officemind.db.")
        query = str(config.get("query") or "").strip()
        if not query:
            out.append("Write the query to check.")
        elif not query.lower().lstrip().startswith(("select", "with", "pragma")):
            out.append("The trigger query must read only (SELECT).")
    elif p == "switch":
        if not any(str(c.get("value") or "").strip() for c in config.get("cases") or []):
            out.append("Add at least one case value.")
    elif p == "filter":
        if not str(config.get("source") or "").strip():
            out.append("Choose the list to filter.")
        if not any(str(r.get("left") or "").strip() for r in config.get("rules") or []):
            out.append("Add at least one condition.")
    elif p == "loop":
        if not str(config.get("source") or "").strip():
            out.append("Choose the list to loop over.")
    elif p == "wait":
        try:
            if not 0 <= int(float(str(config.get("seconds", 5)).strip())) <= 300:
                out.append("Wait between 0 and 300 seconds.")
        except (TypeError, ValueError):
            out.append("The wait must be a number of seconds.")
        until = str(config.get("until") or "").strip()
        if until:
            from datetime import datetime
            try:
                datetime.fromisoformat(until.replace("Z", "+00:00"))
            except ValueError:
                out.append("The wait-until value must be a date and time, for example "
                           "2026-12-31T09:00.")
    elif p == "sub_workflow":
        if not str(config.get("flow_id") or "").strip():
            out.append("Choose the workflow to run.")
    elif p == "compare":
        if not str(config.get("left") or "").strip():
            out.append("Enter the first value to compare.")
    elif p == "set_variables":
        if not any(str(r.get("name") or "").strip() for r in config.get("variables") or []):
            out.append("Add at least one variable.")
    elif p == "edit_fields":
        if not any(str(r.get("name") or "").strip() for r in config.get("fields") or []):
            out.append("Add at least one field.")
    elif p in ("map_data", "convert_json", "aggregate"):
        if not str(config.get("source") or "").strip():
            out.append("Choose the value this step uses.")
    elif p == "split_data":
        if not str(config.get("source") or "").strip():
            out.append("Choose the value to split.")
        if config.get("mode") == "field" and not str(config.get("field") or "").strip():
            out.append("Choose the field to group the list by.")
    elif p == "date_time":
        if config.get("mode") != "now" and not str(config.get("source") or "").strip():
            out.append("Enter the date or time this step uses.")
    elif p == "text":
        if not str(config.get("source") or "").strip():
            out.append("Choose the text this step uses.")
        if config.get("mode") == "Replace" and not str(config.get("find") or "").strip():
            out.append("Enter the text to replace.")
        if config.get("mode") == "Extract with pattern" and not str(config.get("pattern") or "").strip():
            out.append("Enter a regular expression to extract.")
    elif p == "ai_generate":
        if not str(config.get("prompt") or "").strip():
            out.append("Write the prompt for the AI.")
    elif p == "ai_extract":
        if not str(config.get("text") or "").strip():
            out.append("Choose the text the AI reads.")
        if not str(config.get("fields") or "").strip():
            out.append("Name the fields the AI must find.")
    elif p == "ai_classify":
        if not str(config.get("text") or "").strip():
            out.append("Choose the text the AI must classify.")
        if not str(config.get("categories") or "").strip():
            out.append("Name the categories, separated by commas.")
    elif p == "ai_summarize":
        if not str(config.get("text") or "").strip():
            out.append("Choose the text the AI must summarize.")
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
    if p == "task":
        return str(config.get("instruction") or "")[:28]
    if p == "email":
        return f"To {config.get('to')}"[:28] if config.get("to") else "To the agent's employee"
    if p == "mailbox":
        return f"{config.get('limit', 10)} new in {config.get('folder', 'INBOX')}"[:28]
    if p == "channel_email":
        if str(config.get("action", "")).startswith("Read"):
            return f"Read {config.get('limit', 10)} in {config.get('folder', 'INBOX')}"[:28]
        return f"To {config.get('to') or 'the owner'}"[:28]
    if p == "channel_message":
        return f"To {config.get('to') or 'a contact'}"[:28]
    if p in ("word", "pdf", "excel"):
        action = str(config.get("action", ""))
        name = str(config.get("source") or config.get("path") or "").rsplit("/", 1)[-1]
        return f"{action} · {name}"[:30] if name else action[:30]
    if p == "data":
        return "Approval API"
    if p == "integration_action":
        integration = _integration_for(key)
        action = integration.action(config.get("action") or "") if integration else None
        return (action.name if action else integration.name if integration else "")[:28]
    if p == "email_trigger":
        return f"{config.get('limit', 10)} new in {config.get('folder', 'INBOX')}"[:28]
    if p == "db_event":
        return str(config.get("query") or "")[:28]
    if p == "switch":
        return f"{len(config.get('cases') or [])} case(s)"
    if p == "merge":
        return str(config.get("mode") or "Append lists")[:28]
    if p == "filter":
        return f"{len(config.get('rules') or [])} condition(s)"
    if p == "loop":
        return f"For each item in {config.get('source') or 'a list'}"[:28]
    if p == "wait":
        if str(config.get("until") or "").strip():
            return f"Until {config.get('until')}"[:28]
        return f"{config.get('seconds', 5)} second(s)"
    if p == "sub_workflow":
        return f"Run {config.get('flow_id') or 'a workflow'}"[:28]
    if p == "compare":
        return f"{str(config.get('left') or 'value')[:12]} {config.get('op') or 'equals'}"[:28]
    if p == "stop":
        return f"End: {config.get('status') or 'success'}"
    if p == "error_handler":
        return f"{len(config.get('fallback') or [])} fallback value(s)"
    if p == "set_variables":
        return f"{len(config.get('variables') or [])} variable(s)"
    if p == "edit_fields":
        return f"{len(config.get('fields') or [])} field(s)"
    if p == "map_data":
        return f"{len(config.get('mapping') or [])} field(s) mapped"
    if p == "convert_json":
        return "JSON text to data" if config.get("mode") == "parse" else "Data to JSON text"
    if p == "aggregate":
        return str(config.get("operation") or "Count")
    if p == "split_data":
        return str(config.get("mode") or "Chunks").title()
    if p == "date_time":
        return str(config.get("mode") or "format").title()
    if p == "text":
        return str(config.get("mode") or "Trim")
    if p == "ai_generate":
        return "AI text"
    if p == "ai_extract":
        return f"Extract {config.get('fields') or 'fields'}"[:28]
    if p == "ai_classify":
        return f"One of: {config.get('categories') or 'categories'}"[:28]
    if p == "ai_summarize":
        return str(config.get("length") or "Medium").title() + " summary"
    return ""
