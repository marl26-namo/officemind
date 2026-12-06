"""JSON-line protocol helpers shared by Python plugin examples."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any, TextIO


@dataclass(frozen=True)
class PluginRequest:
    action: str
    payload: dict[str, Any]
    permissions: tuple[str, ...]


def read_request(stream: TextIO | None = None) -> PluginRequest:
    source = stream or sys.stdin
    raw = source.readline()
    if not raw:
        raise ValueError("OfficeMind did not send a plugin request.")
    value = json.loads(raw)
    if not isinstance(value, dict) or not isinstance(value.get("action"), str):
        raise ValueError("Plugin request must be a JSON object with an action.")
    payload = value.get("payload", {})
    permissions = value.get("permissions", [])
    if not isinstance(payload, dict) or not isinstance(permissions, list):
        raise ValueError("Plugin request payload and permissions have invalid types.")
    return PluginRequest(value["action"], payload, tuple(permissions))


def write_response(value: dict[str, Any], stream: TextIO | None = None) -> None:
    if not isinstance(value, dict):
        raise TypeError("Plugin response must be a JSON object.")
    destination = stream or sys.stdout
    destination.write(json.dumps(value, ensure_ascii=False) + "\n")
    destination.flush()
