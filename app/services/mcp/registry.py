"""Catalogue of OfficeMind-bundled MCP servers and their client launch entries.

Word is implemented. Excel, PowerPoint and Outlook are declared here so the UI,
policy and approval system already know them; adding one means dropping a
server under ``mcp_servers/<id>/`` that installs the shared gate, then setting
``implemented=True``.
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SERVERS_DIR = PROJECT_ROOT / "mcp_servers"


@dataclass(frozen=True)
class ServerSpec:
    id: str                # also the key used in policy.json
    app: str               # Microsoft application
    title: str
    icon_key: str          # node icon in assets/nodes_icons
    entry_name: str        # key written into the client's config
    launcher: str          # path relative to mcp_servers/
    summary: str
    implemented: bool
    imports: tuple[str, ...] = ()   # modules the server needs

    @property
    def launcher_path(self) -> Path:
        return SERVERS_DIR / self.launcher


SERVERS: tuple[ServerSpec, ...] = (
    ServerSpec(
        "word", "Word", "Word MCP Live", "word", "officemind-word",
        "word/run_word_mcp.py",
        "Create, open, read, edit, format and save documents; tables, comments "
        "and tracked changes, live in the installed Word through COM.",
        True, ("fastmcp", "docx", "win32com.client")),
    ServerSpec("excel", "Excel", "Excel MCP", "excel", "officemind-excel",
               "excel/run_excel_mcp.py", "Workbooks, sheets, ranges, formulas and charts.", False),
    ServerSpec("powerpoint", "PowerPoint", "PowerPoint MCP", "powerpoint", "officemind-powerpoint",
               "powerpoint/run_powerpoint_mcp.py", "Presentations, slides, shapes and notes.", False),
    ServerSpec("outlook", "Outlook", "Outlook MCP", "outlook", "officemind-outlook",
               "outlook/run_outlook_mcp.py", "Mail, calendar and contacts.", False),
)


def get_server(server_id: str) -> ServerSpec:
    for spec in SERVERS:
        if spec.id == server_id:
            return spec
    raise KeyError(server_id)


def python_command() -> str:
    """Python the AI client should use to start a server.

    A frozen OfficeMind build cannot run server scripts itself, so it uses
    ``OFFICEMIND_PYTHON`` or a Python on PATH (same rule as plugins).
    """
    override = os.environ.get("OFFICEMIND_PYTHON")
    if override:
        return override
    if getattr(sys, "frozen", False):
        return shutil.which("python") or shutil.which("py") or "python"
    return sys.executable or "python"


def server_entry(spec: ServerSpec, mcp_home: Path, python: str | None = None) -> dict[str, Any]:
    """The JSON object an AI client needs to launch this server."""
    return {
        "command": python or python_command(),
        "args": [str(spec.launcher_path)],
        "env": {"OFFICEMIND_MCP_HOME": str(mcp_home), "PYTHONUTF8": "1"},
    }


def app_installed(spec: ServerSpec) -> bool:
    progid = {"word": "Word.Application", "excel": "Excel.Application",
              "powerpoint": "PowerPoint.Application", "outlook": "Outlook.Application"}[spec.id]
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid):
            return True
    except OSError:
        return False
