"""The folder listener: start workflows when a file arrives or changes.

The listener keeps a list of every file it has seen (path, size and modified time)
and compares it with the folder on every poll. A new name is a *new file*, a newer
time or size is a *changed file*, and a name that is gone is a *deleted file*. The
saved list is the cursor, so a restart does not report the folder again.

Only file names and times are stored, never the file content.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
from pathlib import Path

KINDS = ("New file", "Changed file", "New or changed file", "Deleted file")
MAX_FILES = 5000


def _load(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def snapshot(folder: Path, pattern: str = "*") -> dict:
    """Every file under ``folder``: ``{relative path: [size, modified]}``."""
    out: dict[str, list] = {}
    try:
        entries = list(folder.glob(pattern or "*"))
    except (OSError, ValueError):
        return out
    for path in entries[:MAX_FILES]:
        try:
            if not path.is_file():
                continue
            stat = path.stat()
            out[str(path.relative_to(folder))] = [int(stat.st_size), int(stat.st_mtime)]
        except (OSError, ValueError):
            continue
    return out


class FolderWatcher:
    """Watch the folders named by active file triggers."""

    def __init__(self, registry, dispatcher, *, store=None, workspace=None, snapshot=None):
        self.registry = registry
        self.dispatcher = dispatcher
        self.store = store
        self.workspace = workspace
        self.snapshot = snapshot or snapshot_folder
        self._memory: dict[str, str] = {}
        self.last_error = ""

    def _cursor(self, key: str) -> str:
        if self.store is not None:
            try:
                return self.store.cursor(key)
            except Exception:
                pass
        return self._memory.get(key, "")

    def _save(self, key: str, value: str) -> None:
        self._memory[key] = value
        if self.store is not None:
            try:
                self.store.set_cursor(key, value)
            except Exception:
                pass

    def folder(self, config: dict) -> Path | None:
        text = str(config.get("folder") or "").strip()
        if not text:
            return None
        path = Path(text).expanduser()
        if not path.is_absolute() and self.workspace is not None:
            path = Path(self.workspace.path) / path
        return path

    def poll(self) -> list[dict]:
        """Check every watched folder once. Returns the dispatch results."""
        self.last_error = ""
        out = []
        for sub in self.registry.files():
            try:
                out.extend(self.check(sub))
            except Exception as exc:         # noqa: BLE001 - one folder must not stop the rest
                self.last_error = f"{sub.get('flow_name', '')}: {exc}"
        return out

    def check(self, sub: dict) -> list[dict]:
        config = sub.get("config") or {}
        folder = self.folder(config)
        if folder is None:
            self.last_error = "Enter the folder to watch."
            return []
        if not folder.is_dir():
            self.last_error = f"The folder {folder} does not exist."
            return []
        pattern = str(config.get("pattern") or "*").strip() or "*"
        kind = str(config.get("events") or "New file")
        if kind not in KINDS:
            kind = "New file"
        key = f"filewatch:{sub['id']}"
        saved = self._cursor(key)
        before = _load(saved, {}) or {}
        now = self.snapshot(folder, pattern)
        if not saved:
            # The first check only remembers the folder: old files start nothing.
            self._save(key, json.dumps(now))
            return []
        events = []
        for name, info in now.items():
            old = before.get(name)
            if old is None and kind in ("New file", "New or changed file"):
                events.append(self._event(sub, folder, name, "created", info))
            elif old is not None and list(old) != list(info) and kind in (
                    "Changed file", "New or changed file"):
                events.append(self._event(sub, folder, name, "changed", info))
        if kind == "Deleted file":
            for name in before:
                if name not in now:
                    events.append(self._event(sub, folder, name, "deleted", []))
        self._save(key, json.dumps(now))
        return [self.dispatcher.dispatch(event) for event in events]

    @staticmethod
    def _event(sub: dict, folder: Path, name: str, event_type: str, info) -> dict:
        full = str(folder / name)
        return {"source": "file", "folder": str(folder), "event_type": event_type,
                "payload": {"file": full, "name": name, "files": [full],
                            "event": event_type, "size": info[0] if info else 0},
                "key": f"file:{sub['flow_id']}:{sub['node_id']}:{event_type}:{name}",
                "note": f"{event_type}: {name}"}


def snapshot_folder(folder: Path, pattern: str = "*") -> dict:
    return snapshot(folder, pattern)


__all__ = ["FolderWatcher", "snapshot", "KINDS"]
