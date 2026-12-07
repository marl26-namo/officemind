"""Per-server permission policy stored in ``policy.json``.

Every tool is classified as ``read``, ``write`` or ``destructive`` and each
class maps to a mode: ``allow`` (run), ``ask`` (needs approval in OfficeMind)
or ``deny``. Individual tools can be overridden, and ``allowed_dirs`` can
confine tools that take a file path to a set of folders.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .paths import atomic_write_text, mcp_home

CATEGORIES = ("read", "write", "destructive")
MODES = ("allow", "ask", "deny")
DEFAULT_MODES = {"read": "allow", "write": "ask", "destructive": "ask"}
POLICY_FILE = "policy.json"

# Argument names that carry a file-system path in the bundled servers.
_PATH_KEYS = {"filename", "file_path", "path", "source", "destination",
              "source_path", "destination_path", "output_path", "output",
              "directory", "folder", "image_path"}


def _policy_path(home) -> Path:
    return mcp_home(home) / POLICY_FILE


def default_server_policy() -> dict[str, Any]:
    return {"enabled": True, "default": dict(DEFAULT_MODES), "tools": {},
            "allowed_dirs": []}


def load_policy(home=None) -> dict[str, Any]:
    """Load the policy. A missing file means defaults; an unreadable or
    corrupt file fails closed (``"_corrupt"``: every call needs approval)."""
    path = _policy_path(home)
    if not path.exists():
        return {"version": 1, "servers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("servers", {}), dict):
            raise ValueError("policy must be an object with a 'servers' object")
        return data
    except (OSError, ValueError):
        return {"version": 1, "servers": {}, "_corrupt": True}


def save_policy(policy: dict[str, Any], home=None) -> None:
    clean = {"version": 1, "servers": {}}
    for sid, sp in (policy.get("servers") or {}).items():
        clean["servers"][sid] = normalize_server_policy(sp)
    atomic_write_text(_policy_path(home), json.dumps(clean, indent=2) + "\n")


def normalize_server_policy(sp: Any) -> dict[str, Any]:
    out = default_server_policy()
    if not isinstance(sp, dict):
        return out
    out["enabled"] = bool(sp.get("enabled", True))
    modes = sp.get("default")
    if isinstance(modes, dict):
        for cat in CATEGORIES:
            value = modes.get(cat)
            # An unknown value is treated as the safe middle ground.
            out["default"][cat] = value if value in MODES else "ask"
    tools = sp.get("tools")
    if isinstance(tools, dict):
        out["tools"] = {str(k): v if v in MODES else "ask" for k, v in tools.items()}
    dirs = sp.get("allowed_dirs")
    if isinstance(dirs, list):
        out["allowed_dirs"] = [str(d) for d in dirs if str(d).strip()]
    return out


def server_policy(policy: dict[str, Any], server_id: str) -> dict[str, Any]:
    if policy.get("_corrupt"):
        sp = default_server_policy()
        sp["default"] = {c: "ask" for c in CATEGORIES}
        return sp
    return normalize_server_policy((policy.get("servers") or {}).get(server_id))


def decide_mode(sp: dict[str, Any], tool: str, category: str) -> str:
    if not sp["enabled"]:
        return "deny"
    if tool in sp["tools"]:
        return sp["tools"][tool]
    return sp["default"].get(category, "ask")


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def check_paths(sp: dict[str, Any], args: dict[str, Any]) -> str | None:
    """Return an error message when a path argument leaves ``allowed_dirs``."""
    dirs = sp.get("allowed_dirs") or []
    if not dirs:
        return None
    roots = [Path(os.path.realpath(os.path.expanduser(d))) for d in dirs]
    for key, value in args.items():
        if not isinstance(value, str) or not value.strip():
            continue
        lowered = key.lower()
        if lowered not in _PATH_KEYS and "filename" not in lowered and not lowered.endswith("_path"):
            continue
        target = Path(os.path.realpath(os.path.expanduser(value)))
        if not any(_is_within(target, root) for root in roots):
            return (f"'{key}' points outside the folders allowed in OfficeMind "
                    f"(MCP Servers > Permissions): {value}")
    return None
