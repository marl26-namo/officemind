"""Run history: one file per run in ``runs/`` (what each step did, with secrets masked)."""
from __future__ import annotations

import re

from .datastore import RecordStore, new_id, now_iso

KEEP_PER_FLOW = 50
_MASK = re.compile(r"(?i)^(authorization|x-api-key|api[-_]?key|token|password|secret)$")


def mask(value):
    """A copy of ``value`` with header/field values that look secret hidden."""
    if isinstance(value, dict):
        return {k: ("••••" if _MASK.match(str(k)) and v else mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return value


class RunStore:
    def __init__(self, workspace):
        self.store = RecordStore(workspace, "runs")

    def start(self, flow: dict, mode: str) -> dict:
        # The flow is kept with the run so a failed run can be retried later, after
        # the workflow file has changed or gone.
        payload = {"id": flow.get("id", ""), "name": flow.get("name", ""),
                   "nodes": flow.get("nodes") or [], "edges": flow.get("edges") or []}
        record = {"id": new_id("run"), "flow_id": flow["id"], "flow": flow.get("name", ""), "mode": mode,
                  "status": "running", "started": now_iso(), "finished": "", "steps": [],
                  "payload": payload}
        return self.store.put(record)

    def save(self, record: dict) -> dict:
        saved = self.store.put(record)
        self.store.prune(KEEP_PER_FLOW, "started", lambda r: r.get("flow_id") == record.get("flow_id"))
        return saved

    def for_flow(self, flow_id: str) -> list[dict]:
        runs = [r for r in self.store.list() if r.get("flow_id") == flow_id]
        return sorted(runs, key=lambda r: r["started"], reverse=True)

    def forget_flow(self, flow_id: str) -> None:
        for r in self.for_flow(flow_id):
            self.store.delete(r["id"])
