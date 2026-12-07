"""Safe reading, validating and overwriting of AI-client MCP config files.

Overwriting is what the user asked for, so it is the default, but it is made
recoverable: JSON is validated first, the old file is backed up, and the new
file is written atomically.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_BACKUPS = 20


class ConfigError(Exception):
    pass


@dataclass
class WriteResult:
    path: Path
    backup: Path | None
    dropped_keys: list[str] = field(default_factory=list)


def read_config(path: Path) -> str:
    """Raw text of the file ('' if it does not exist yet)."""
    path = Path(path)
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc


def parse_config(text: str) -> dict[str, Any]:
    """Strict JSON object, with a readable error that points at the line."""
    if not text.strip():
        raise ConfigError("The JSON is empty.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ConfigError("The top level of an MCP config must be a JSON object { ... }.")
    return data


def pretty(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def servers_of(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key, {})
    return value if isinstance(value, dict) else {}


def _backup_dir(backup_root: Path, client_id: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in client_id)[:60]
    return Path(backup_root) / safe


def make_backup(path: Path, backup_root: Path, client_id: str) -> Path | None:
    path = Path(path)
    if not path.is_file():
        return None
    folder = _backup_dir(backup_root, client_id)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"{stamp}-{path.name}"
    counter = 1
    while target.exists():
        counter += 1
        target = folder / f"{stamp}-{counter}-{path.name}"
    shutil.copy2(path, target)
    old = sorted(folder.iterdir(), key=lambda p: p.name)
    for stale in old[:-MAX_BACKUPS]:
        try:
            stale.unlink()
        except OSError:
            pass
    return target


def list_backups(backup_root: Path, client_id: str) -> list[Path]:
    folder = _backup_dir(backup_root, client_id)
    if not folder.is_dir():
        return []
    return sorted(folder.iterdir(), key=lambda p: p.name, reverse=True)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.officemind.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    except OSError as exc:
        raise ConfigError(f"Cannot write {path}: {exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def preview_dropped_keys(path: Path, new_text: str) -> list[str]:
    """Top-level keys the existing file has that the new JSON would remove."""
    try:
        old = parse_config(read_config(path))
    except ConfigError:
        return []
    new = parse_config(new_text)
    return sorted(k for k in old if k not in new)


def overwrite_config(path: Path, new_text: str, backup_root: Path,
                     client_id: str) -> WriteResult:
    """Replace the file with exactly the pasted JSON (after validating it)."""
    data = parse_config(new_text)
    dropped = preview_dropped_keys(path, new_text)
    backup = make_backup(path, backup_root, client_id)
    _atomic_write(Path(path), pretty(data))
    return WriteResult(Path(path), backup, dropped)


def merge_servers(path: Path, new_text: str, servers_key: str, backup_root: Path,
                  client_id: str) -> WriteResult:
    """Keep the rest of the file and only add/replace the pasted servers."""
    incoming = parse_config(new_text)
    existing_text = read_config(path)
    existing = parse_config(existing_text) if existing_text.strip() else {}
    key = servers_key if servers_key in incoming else (
        "mcpServers" if "mcpServers" in incoming else "servers" if "servers" in incoming else servers_key)
    merged_servers = dict(servers_of(existing, servers_key))
    merged_servers.update(servers_of(incoming, key))
    existing[servers_key] = merged_servers
    backup = make_backup(path, backup_root, client_id)
    _atomic_write(Path(path), pretty(existing))
    return WriteResult(Path(path), backup, [])


def restore_backup(backup: Path, path: Path, backup_root: Path, client_id: str) -> WriteResult:
    text = Path(backup).read_text(encoding="utf-8-sig")
    parse_config(text)
    current_backup = make_backup(path, backup_root, client_id)
    _atomic_write(Path(path), text)
    return WriteResult(Path(path), current_backup, [])


def insert_server(text: str, servers_key: str, name: str, entry: dict[str, Any]) -> str:
    """Return ``text`` with one server entry added (editor content stays JSON)."""
    data = parse_config(text) if text.strip() else {}
    servers = servers_of(data, servers_key)
    servers[name] = entry
    data[servers_key] = servers
    return pretty(data)
