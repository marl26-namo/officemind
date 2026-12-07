"""Find the MCP configuration file of each installed desktop AI client."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ClientSpec:
    id: str
    name: str
    path: Path
    servers_key: str = "mcpServers"   # VS Code uses "servers"
    note: str = ""                    # shown when the file holds more than MCP data


@dataclass(frozen=True)
class DetectedClient:
    id: str
    name: str
    path: Path
    servers_key: str
    note: str
    exists: bool       # the config file itself exists
    custom: bool = False


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def known_clients(home: Path | None = None) -> list[ClientSpec]:
    home = home or Path.home()
    if os.name == "nt":
        claude_desktop = _appdata() / "Claude" / "claude_desktop_config.json"
        vscode = _appdata() / "Code" / "User" / "mcp.json"
    elif sys.platform == "darwin":
        support = home / "Library" / "Application Support"
        claude_desktop = support / "Claude" / "claude_desktop_config.json"
        vscode = support / "Code" / "User" / "mcp.json"
    else:
        claude_desktop = home / ".config" / "Claude" / "claude_desktop_config.json"
        vscode = home / ".config" / "Code" / "User" / "mcp.json"
    return [
        ClientSpec("claude-desktop", "Claude Desktop", claude_desktop),
        ClientSpec("claude-code", "Claude Code", home / ".claude.json",
                   note="This file also stores Claude Code's projects and settings."),
        ClientSpec("cursor", "Cursor", home / ".cursor" / "mcp.json"),
        ClientSpec("windsurf", "Windsurf", home / ".codeium" / "windsurf" / "mcp_config.json"),
        ClientSpec("vscode", "VS Code (Copilot)", vscode, servers_key="servers"),
        ClientSpec("gemini-cli", "Gemini CLI", home / ".gemini" / "settings.json",
                   note="This file also stores Gemini CLI's other settings."),
    ]


def detect_clients(custom_paths: list[str] | None = None,
                   home: Path | None = None) -> list[DetectedClient]:
    """Clients that are installed (their config file or app folder exists),
    plus any path the user added by hand."""
    found: list[DetectedClient] = []
    seen: set[str] = set()
    for spec in known_clients(home):
        exists = spec.path.is_file()
        # Installed = config exists, or the app's own folder exists (the file
        # is then created on first save). ~/.claude.json has no folder of its own.
        own_folder = spec.path.parent != (home or Path.home()) and spec.path.parent.is_dir()
        if exists or own_folder:
            found.append(DetectedClient(spec.id, spec.name, spec.path,
                                        spec.servers_key, spec.note, exists))
            seen.add(_key(spec.path))
    for raw in custom_paths or []:
        path = Path(raw).expanduser()
        if _key(path) in seen:
            continue
        seen.add(_key(path))
        found.append(DetectedClient(f"custom:{path}", path.name or str(path), path,
                                    guess_servers_key(path), "", path.is_file(), True))
    return found


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def guess_servers_key(path: Path) -> str:
    """Use the key already in the file; VS Code style files use ``servers``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            if "mcpServers" in data:
                return "mcpServers"
            if "servers" in data:
                return "servers"
    except (OSError, ValueError):
        pass
    return "mcpServers"


class CustomPathStore:
    """Remembers config paths the user added manually (JSON list on disk)."""

    def __init__(self, file: Path):
        self.file = Path(file)

    def load(self) -> list[str]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return [p for p in data if isinstance(p, str)]
        except (OSError, ValueError, TypeError):
            return []

    def add(self, path: str) -> None:
        paths = self.load()
        if _key(Path(path)) not in {_key(Path(p)) for p in paths}:
            paths.append(str(path))
            self._save(paths)

    def remove(self, path: str) -> None:
        self._save([p for p in self.load() if _key(Path(p)) != _key(Path(path))])

    def _save(self, paths: list[str]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(paths, indent=2), encoding="utf-8")
