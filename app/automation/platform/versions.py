"""Version history: a saved copy of a workflow each time it changes.

Every save makes one record in ``versions/`` inside the workspace. A version keeps
the whole workflow, so restoring it is exact. Old versions are pruned, so the folder
stays small.

Plain Python, no Qt.
"""
from __future__ import annotations

import copy
import hashlib
import json

from ...services.datastore import RecordStore, now_iso

KEEP_PER_FLOW = 50


class VersionStore:
    def __init__(self, workspace):
        self.store = RecordStore(workspace, "versions")

    # -- writing ---------------------------------------------------------
    def record(self, stem: str, flow: dict, *, author: str = "",
               note: str = "") -> dict:
        """Save one snapshot of ``flow`` with the next number for that workflow."""
        history = self.history(str(flow.get("id") or ""))
        number = max((int(v.get("number") or 0) for v in history), default=0) + 1
        snapshot = copy.deepcopy(flow)
        for key in ("stem", "error"):
            snapshot.pop(key, None)
        record = {
            "id": f"ver_{flow.get('id')}_{number:04d}",
            "flow_id": str(flow.get("id") or ""), "stem": stem,
            "name": str(flow.get("name") or ""), "number": number,
            "author": author, "note": note or f"Saved {number}",
            "nodes": len(flow.get("nodes") or []), "edges": len(flow.get("edges") or []),
            "created": now_iso(), "flow": snapshot,
            "hash": _hash(snapshot),
        }
        saved = self.store.put(record)
        self._prune(record["flow_id"])
        return saved

    def _prune(self, flow_id: str) -> None:
        records = self.history(flow_id)
        for old in records[KEEP_PER_FLOW:]:
            self.store.delete(old["id"])

    # -- reading ---------------------------------------------------------
    def history(self, flow_id: str) -> list[dict]:
        """Newest first, without the workflow copy (use ``get`` for that)."""
        rows = [self._summary(r) for r in self.store.list()
                if str(r.get("flow_id")) == str(flow_id)]
        return sorted(rows, key=lambda r: int(r.get("number") or 0), reverse=True)

    @staticmethod
    def _summary(record: dict) -> dict:
        return {k: record.get(k) for k in
                ("id", "flow_id", "stem", "name", "number", "author", "note",
                 "nodes", "edges", "created", "hash")}

    def get(self, version_id: str) -> dict | None:
        return self.store.get(version_id)

    def restore(self, version_id: str) -> dict:
        """The saved workflow, ready to write to a ``.flow`` file."""
        record = self.store.get(version_id)
        if record is None or not isinstance(record.get("flow"), dict):
            raise KeyError(version_id)
        return copy.deepcopy(record["flow"])

    def compare(self, version_id: str, flow: dict) -> dict:
        """What changed since a version: added, removed, renamed and edited steps."""
        old = self.restore(version_id)
        before = {n.get("id"): n for n in old.get("nodes") or []}
        after = {n.get("id"): n for n in flow.get("nodes") or []}
        added = [after[k].get("name", k) for k in after if k not in before]
        removed = [before[k].get("name", k) for k in before if k not in after]
        renamed = [f"{before[k].get('name', k)} → {after[k].get('name', k)}"
                   for k in after if k in before
                   and before[k].get("name") != after[k].get("name")]
        changed = [after[k].get("name", k) for k in after if k in before
                   and before[k].get("config") != after[k].get("config")]
        return {"added": added, "removed": removed, "renamed": renamed,
                "changed": changed,
                "edges_before": len(old.get("edges") or []),
                "edges_after": len(flow.get("edges") or [])}

    def forget_flow(self, flow_id: str) -> None:
        for row in self.history(flow_id):
            self.store.delete(row["id"])


def _hash(flow: dict) -> str:
    text = json.dumps(flow, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
