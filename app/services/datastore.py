"""File-system record store: one encrypted JSON file per record, inside the workspace.

Every kind of app data that is not a ``.flow`` file (credentials, approvals, run history,
agent profiles ...) goes through :class:`RecordStore`, so they all share the same rules:

* files live in a workspace folder (``credentials/``, ``approvals/``, ``runs/`` ...), are
  encrypted with the workspace key and travel with its backup;
* a record is a dict with a safe string ``id``; the file is ``<folder>/<id>.json``;
* without a workspace the store keeps records in memory, so the UI works before one is open;
* a database can replace this later by implementing the same five methods
  (``list``, ``get``, ``put``, ``update``, ``delete``).

Plain Python, no Qt.
"""
from __future__ import annotations

import copy
import re
import threading
import uuid
from datetime import datetime, timezone

from .workspace import WorkspaceError

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")

# One lock per record, shared by every store in the app. The HTTP answer page, the
# scheduler thread and the window all change the same approval record.
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(key: str) -> threading.RLock:
    with _LOCKS_GUARD:
        found = _LOCKS.get(key)
        if found is None:
            found = _LOCKS[key] = threading.RLock()
        return found


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class RecordStore:
    def __init__(self, workspace, folder: str):
        self.workspace = workspace
        self.folder = folder.strip("/\\")
        self._memory: dict[str, dict] = {}

    # -- helpers
    @staticmethod
    def _check(record_id: str) -> str:
        if not isinstance(record_id, str) or not _SAFE_ID.match(record_id) or record_id.startswith("."):
            raise ValueError(f"'{record_id}' is not a valid record id.")
        return record_id

    def _relative(self, record_id: str) -> str:
        return f"{self.folder}/{self._check(record_id)}.json"

    def lock(self, record_id: str) -> threading.RLock:
        """The lock of one record, shared by every writer in the app."""
        base = str(getattr(self.workspace, "path", "") or "") if self.workspace else "memory"
        return _lock_for(f"{base}|{self.folder}|{self._check(record_id)}")

    # -- API
    def ids(self) -> list[str]:
        if self.workspace is None:
            return sorted(self._memory)
        directory = self.workspace.folder(self.folder)
        return sorted(p.stem for p in directory.glob("*.json"))

    def get(self, record_id: str, default=None):
        if self.workspace is None:
            record = self._memory.get(self._check(record_id))
            return copy.deepcopy(record) if record is not None else default
        try:
            return self.workspace.read_json(self._relative(record_id), default)
        except WorkspaceError:
            return default          # unreadable file: left on disk, never overwritten silently

    def list(self) -> list[dict]:
        out = []
        for record_id in self.ids():
            record = self.get(record_id)
            if isinstance(record, dict):
                out.append(record)
        return out

    def put(self, record: dict) -> dict:
        record = copy.deepcopy(record)
        record.setdefault("id", new_id(self.folder[:3] or "rec"))
        with self.lock(record["id"]):
            record.setdefault("created", now_iso())
            record["modified"] = now_iso()
            if self.workspace is None:
                self._memory[self._check(record["id"])] = record
            else:
                self.workspace.write_json(self._relative(record["id"]), record)
            return copy.deepcopy(record)

    def update(self, record_id: str, **changes) -> dict:
        with self.lock(record_id):
            record = self.get(record_id)
            if record is None:
                raise KeyError(record_id)
            record.update(changes)
            return self.put(record)

    def delete(self, record_id: str) -> None:
        if self.workspace is None:
            self._memory.pop(self._check(record_id), None)
            return
        try:
            self.workspace._resolve(self._relative(record_id)).unlink()
        except FileNotFoundError:
            pass

    def prune(self, keep: int, sort_key: str = "created", where=None) -> None:
        """Keep only the newest ``keep`` records (among those matching ``where``)."""
        records = [r for r in self.list() if where is None or where(r)]
        records.sort(key=lambda r: r.get(sort_key, ""), reverse=True)
        for old in records[keep:]:
            self.delete(old["id"])
