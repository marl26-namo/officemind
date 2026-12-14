"""Keep the steps of one run, in order, and answer questions about them.

The UI uses it to show a live list and to colour each node on the canvas. It holds
no workflow logic; the executor gives it finished steps.

Plain Python, no Qt.
"""
from __future__ import annotations

from typing import Callable


class StepManager:
    def __init__(self):
        self.steps: list[dict] = []
        self._listeners: list[Callable[[dict], None]] = []

    def add_listener(self, listener: Callable[[dict], None]) -> None:
        self._listeners.append(listener)

    def record(self, step: dict) -> dict:
        """Store one finished step and tell every listener."""
        self.steps.append(step)
        for listener in list(self._listeners):
            try:
                listener(step)
            except Exception:                # a listener must not stop the run
                pass
        return step

    def for_node(self, node_id: str) -> list[dict]:
        return [s for s in self.steps if s.get("node_id") == node_id]

    def last_for_node(self, node_id: str) -> dict | None:
        found = self.for_node(node_id)
        return found[-1] if found else None

    def statuses(self) -> dict[str, str]:
        """The last status of every node that ran."""
        out: dict[str, str] = {}
        for step in self.steps:
            out[str(step.get("node_id"))] = str(step.get("status") or "")
        return out

    def counts(self) -> dict[str, int]:
        counts = {"success": 0, "error": 0, "skipped": 0, "waiting": 0}
        for step in self.steps:
            status = str(step.get("status") or "")
            if status in counts:
                counts[status] += 1
        return counts

    def summary(self) -> dict:
        return {"total": len(self.steps), "counts": self.counts(),
                "duration_ms": sum(int(s.get("duration_ms") or 0) for s in self.steps)}

    def reset(self) -> None:
        self.steps.clear()
