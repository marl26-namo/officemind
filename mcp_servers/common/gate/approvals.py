"""File-based approval queue between an MCP server and the OfficeMind app.

Server side: ``request_approval`` drops ``pending/<id>.json`` and waits for
``decisions/<id>.json``. App side: ``list_pending`` / ``decide``. The app also
touches a heartbeat file so a server can refuse immediately, instead of
hanging, when OfficeMind is not running.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from typing import Any, Callable

from .paths import atomic_write_text, mcp_home

DECISIONS = ("approve", "approve_session", "deny")
HEARTBEAT_FILE = "app.heartbeat"
DEFAULT_TIMEOUT = 120.0
_ID = re.compile(r"^[0-9a-f]{32}$")
_SENSITIVE = re.compile(r"pass(word)?|secret|token|api[_-]?key|credential", re.I)


def _dirs(home):
    base = mcp_home(home) / "approvals"
    return base / "pending", base / "decisions"


def touch_heartbeat(home=None) -> None:
    path = mcp_home(home) / HEARTBEAT_FILE
    atomic_write_text(path, str(time.time()))


def app_online(home=None, max_age: float = 15.0, now: Callable[[], float] = time.time) -> bool:
    try:
        return now() - float((mcp_home(home) / HEARTBEAT_FILE).read_text()) <= max_age
    except (OSError, ValueError):
        return False


def summarize_args(args: dict[str, Any]) -> dict[str, str]:
    """Short, secret-free view of tool arguments for the approval dialog."""
    out: dict[str, str] = {}
    for key, value in list(args.items())[:20]:
        if _SENSITIVE.search(str(key)):
            out[str(key)] = "••••••"
            continue
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        out[str(key)] = text if len(text) <= 200 else f"{text[:200]}… ({len(text)} chars)"
    return out


def request_approval(server_id: str, app_label: str, tool: str, category: str,
                     args: dict[str, Any], home=None, timeout: float | None = None,
                     poll: float = 0.4, now: Callable[[], float] = time.time,
                     sleep: Callable[[float], None] = time.sleep) -> str:
    """Block until the user decides. Returns ``approve``, ``approve_session``,
    ``deny``, ``timeout`` or ``app_offline``."""
    if timeout is None:
        try:
            timeout = float(os.environ.get("OFFICEMIND_MCP_APPROVAL_TIMEOUT", DEFAULT_TIMEOUT))
        except ValueError:
            timeout = DEFAULT_TIMEOUT
    if not app_online(home, now=now):
        return "app_offline"
    pending_dir, decision_dir = _dirs(home)
    request_id = uuid.uuid4().hex
    created = now()
    payload = {"id": request_id, "server": server_id, "app": app_label,
               "tool": tool, "category": category, "args": summarize_args(args),
               "created": created, "expires": created + timeout, "pid": os.getpid()}
    pending = pending_dir / f"{request_id}.json"
    decision = decision_dir / f"{request_id}.json"
    atomic_write_text(pending, json.dumps(payload))
    try:
        while now() < payload["expires"]:
            if decision.exists():
                try:
                    value = json.loads(decision.read_text(encoding="utf-8")).get("decision")
                except (OSError, ValueError):
                    value = None
                return value if value in DECISIONS else "deny"
            sleep(poll)
        return "timeout"
    finally:
        for path in (pending, decision):
            try:
                path.unlink()
            except OSError:
                pass


def list_pending(home=None, now: Callable[[], float] = time.time) -> list[dict[str, Any]]:
    pending_dir, _ = _dirs(home)
    items = []
    if not pending_dir.is_dir():
        return items
    for path in pending_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not _ID.match(str(data.get("id", ""))):
            continue
        if data.get("expires", 0) < now():
            continue  # the waiting server already gave up
        items.append(data)
    return sorted(items, key=lambda d: d.get("created", 0))


def decide(request_id: str, decision: str, home=None) -> None:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if not _ID.match(request_id):
        raise ValueError("invalid request id")
    _, decision_dir = _dirs(home)
    atomic_write_text(decision_dir / f"{request_id}.json",
                      json.dumps({"decision": decision, "at": time.time()}))
