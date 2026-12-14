"""The execution history: list runs, open one, read its steps, retry or stop it.

This is the data behind the Executions screen. It reads two places, because older
runs were saved as one JSON file per run before the queue existed:

* the Phase 5 database (``data/executions.db``): status, steps, timing and errors;
* the older ``runs/`` folder: one record per run.

Both are shown in one list. A new run has an input and output for every step, so a
person can see exactly what a Gmail step sent and what Gmail answered.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ...services.runs import RunStore
from ..runtime.store import ExecutionStore
from . import errors


def _moment(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _duration(started, finished) -> int:
    first, last = _moment(started), _moment(finished)
    if first is None or last is None:
        return 0
    return max(0, int((last - first).total_seconds() * 1000))


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        return str(value)


class ExecutionHistory:
    """Read and control every run of one workspace."""

    def __init__(self, workspace=None, *, store: ExecutionStore | None = None,
                 run_store: RunStore | None = None):
        self.workspace = workspace
        self._own_store = store is None
        if store is None:
            path = (Path(workspace.path) / "data" / "executions.db") \
                if workspace is not None else ":memory:"
            store = ExecutionStore(path)
        self.store = store
        self.run_store = run_store or (RunStore(workspace) if workspace is not None else None)

    def close(self) -> None:
        if self._own_store:
            self.store.close()

    # -- list ------------------------------------------------------------
    def list_runs(self, *, flow_id: str = "", status: str = "", search: str = "",
                  limit: int = 200) -> list[dict]:
        """Newest first. ``search`` matches the workflow name or the run id."""
        rows = [self._summary(r) for r in self.store.list(limit=max(1, int(limit)))]
        rows += [self._legacy(r) for r in self._legacy_records()]
        seen, merged = set(), []
        for row in sorted(rows, key=lambda r: str(r.get("started") or ""), reverse=True):
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            if flow_id and row.get("flow_id") != flow_id:
                continue
            if status and row.get("status") != status:
                continue
            needle = str(search or "").strip().lower()
            if needle and needle not in f"{row.get('flow', '')} {row['id']}".lower():
                continue
            merged.append(row)
            if len(merged) >= max(1, int(limit)):
                break
        return merged

    def _legacy_records(self) -> list[dict]:
        if self.run_store is None:
            return []
        try:
            return self.run_store.store.list()
        except Exception:                     # one damaged file must not hide the rest
            return []

    def _summary(self, record: dict) -> dict:
        return {
            "id": record.get("id", ""), "flow_id": record.get("flow_id", ""),
            "flow": record.get("flow_name") or "Workflow",
            "mode": record.get("mode", "manual"), "status": record.get("status", ""),
            "started": record.get("started", ""), "finished": record.get("finished", ""),
            "duration_ms": _duration(record.get("started"), record.get("finished")),
            "error": record.get("error", ""), "attempts": int(record.get("attempts") or 0),
            "parent_id": record.get("parent_id", ""), "source": "queue",
            "steps": len(self.store.steps(record["id"])) if record.get("id") else 0,
        }

    @staticmethod
    def _legacy(record: dict) -> dict:
        steps = record.get("steps") or []
        return {"id": record.get("id", ""), "flow_id": record.get("flow_id", ""),
                "flow": record.get("flow") or "Workflow", "mode": record.get("mode", ""),
                "status": record.get("status", ""), "started": record.get("started", ""),
                "finished": record.get("finished", ""),
                "duration_ms": _duration(record.get("started"), record.get("finished")),
                "error": record.get("error", ""), "attempts": 0, "parent_id": "",
                "source": "file", "steps": len(steps)}

    # -- one run ---------------------------------------------------------
    def detail(self, run_id: str) -> dict:
        """The run with its steps, per-node time, errors and log lines."""
        record = self.store.get(run_id)
        steps: list[dict] = []
        saved = None
        if record is not None:
            steps = self.store.steps(run_id)
            saved = record
        else:
            for candidate in self._legacy_records():
                if candidate.get("id") == run_id:
                    saved = candidate
                    steps = list(candidate.get("steps") or [])
                    break
        if saved is None:
            raise KeyError(run_id)
        run = self._summary(saved) if record is not None else self._legacy(saved)
        names = {str(n.get("id")): str(n.get("name") or n.get("type") or "Step")
                 for n in (saved.get("payload") or {}).get("nodes") or []}
        clean = []
        for step in steps:
            error = errors.explain(step) if str(step.get("status")) == "error" else {}
            item = dict(step)
            item.setdefault("name", names.get(str(step.get("node_id")), "") or
                            str(step.get("type") or "Step"))
            item["duration_ms"] = int(step.get("duration_ms") or 0)
            item["input_text"] = _text(step.get("input"))
            item["output_text"] = _text(step.get("output"))
            item["error"] = error
            item["error_text"] = errors.sentence(error)
            clean.append(item)
        return {"run": run, "steps": clean,
                "errors": [s for s in clean if s.get("error_text")],
                "logs": self.logs(run_id, run=run, steps=clean)}

    def steps(self, run_id: str) -> list[dict]:
        return self.detail(run_id)["steps"]

    # -- logs ------------------------------------------------------------
    def logs(self, run_id: str, *, run: dict | None = None,
             steps: list[dict] | None = None) -> list[dict]:
        """The saved JSON lines when there are any, else lines made from the steps."""
        path = (Path(self.workspace.path) / "runs" / f"{run_id}.jsonl") \
            if self.workspace is not None else None
        if path is not None and path.exists():
            lines = []
            try:
                for row in path.read_text(encoding="utf-8").splitlines():
                    if row.strip():
                        entry = json.loads(row)
                        if isinstance(entry, dict):
                            lines.append(entry)
                if lines:
                    return lines
            except (OSError, ValueError):
                pass
        run = run or (self.store.get(run_id) or {})
        steps = steps if steps is not None else (
            self.store.steps(run_id) if run.get("id") else [])
        lines = [{"time": run.get("started", ""), "event": "started",
                  "flow": run.get("flow", ""), "mode": run.get("mode", "")}]
        for step in steps:
            lines.append({"time": step.get("started", ""), "event": "step",
                          "node_id": step.get("node_id", ""), "status": step.get("status", ""),
                          "note": step.get("note", ""),
                          "duration_ms": step.get("duration_ms", 0)})
            if step.get("error_text"):
                lines.append({"time": step.get("started", ""), "event": "error",
                              "node_id": step.get("node_id", ""),
                              "note": step["error_text"]})
        lines.append({"time": run.get("finished", ""), "event": "finished",
                      "status": run.get("status", ""), "note": run.get("error", "")})
        return lines

    # -- control ---------------------------------------------------------
    def retry(self, run_id: str, manager, *, from_failed_step: bool = False) -> str:
        """Queue the same workflow and input again; returns the new run id."""
        record = self.store.get(run_id)
        initial = (record or {}).get("initial") or {}
        steps = self.store.steps(run_id) if record is not None else []
        if record is None:
            # A run saved as a file before the queue existed keeps its own flow copy.
            saved = next((r for r in self._legacy_records() if r.get("id") == run_id), None)
            if saved is None:
                raise KeyError(run_id)
            record = saved
            steps = list(saved.get("steps") or [])
        payload = record.get("payload") or {}
        if not payload.get("nodes"):
            raise ValueError("This run has no saved workflow to retry.")
        start, port = "", 0
        if from_failed_step:
            failed = next((s for s in steps if str(s.get("status")) == "error"), None)
            if failed is not None:
                start, port = str(failed.get("node_id") or ""), 0
        return manager.enqueue(payload, mode="retry", initial=initial,
                               priority=10, parent_id=run_id, start_node=start,
                               start_port=port)

    def stop(self, run_id: str, manager) -> bool:
        """Ask a queued or running run to stop. True when the request was accepted."""
        return bool(manager.cancel(run_id))

    # -- overview --------------------------------------------------------
    def stats(self) -> dict:
        counts = {"success": 0, "error": 0, "running": 0, "waiting": 0,
                  "queued": 0, "cancelled": 0, "stopped": 0, "retrying": 0}
        for row in self.list_runs(limit=10000):
            status = str(row.get("status") or "")
            if status in counts:
                counts[status] += 1
        counts["total"] = sum(counts.values())
        return counts

    def node_times(self, run_id: str) -> dict[str, int]:
        """Total time per node in one run (a loop node adds each visit)."""
        out: dict[str, int] = {}
        for step in self.steps(run_id):
            key = str(step.get("node_id") or "")
            out[key] = out.get(key, 0) + int(step.get("duration_ms") or 0)
        return out
