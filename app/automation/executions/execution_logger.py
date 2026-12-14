"""A log of one run: each step and the final result, with secrets masked.

The log lives in memory. When a file path is given, the same lines are also written
there as JSON lines (one object per line), which is easy to read and easy to send to
support. A disk problem never stops a run.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ...services.runs import mask


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ExecutionLogger:
    def __init__(self, run_id: str = "", path: str | Path | None = None):
        self.run_id = run_id
        self.path = Path(path) if path else None
        self.entries: list[dict] = []

    def event(self, kind: str, **fields) -> dict:
        """Add one line to the log (``started``, ``step``, ``finished`` ...)."""
        entry = mask({"time": _now(), "run_id": self.run_id, "event": kind,
                      **{k: v for k, v in fields.items() if v is not None}})
        self.entries.append(entry)
        self._write(entry)
        return entry

    def step(self, step: dict) -> dict:
        return self.event("step", node_id=step.get("node_id"), name=step.get("name"),
                          type=step.get("type"), status=step.get("status"),
                          note=step.get("note"), duration_ms=step.get("duration_ms"))

    def finish(self, result: dict) -> dict:
        return self.event("finished", status=result.get("status"),
                          steps=len(result.get("steps") or []),
                          duration_ms=result.get("duration_ms"),
                          error=result.get("error"))

    def _write(self, entry: dict) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            self.path = None             # a read-only disk must not stop the run
