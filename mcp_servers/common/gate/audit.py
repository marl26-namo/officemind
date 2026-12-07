"""Append-only JSON-lines audit log of every gated tool call."""
from __future__ import annotations

import json
import time
from typing import Any

from .paths import mcp_home

AUDIT_FILE = "audit.jsonl"
_MAX_BYTES = 5 * 1024 * 1024


def log_event(event: dict[str, Any], home=None) -> None:
    """Best effort: a logging failure must never break a tool call."""
    try:
        folder = mcp_home(home)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / AUDIT_FILE
        if path.exists() and path.stat().st_size > _MAX_BYTES:
            path.replace(folder / (AUDIT_FILE + ".1"))
        record = {"ts": round(time.time(), 3), **event}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def tail_events(limit: int = 200, home=None) -> list[dict[str, Any]]:
    path = mcp_home(home) / AUDIT_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events[::-1]
