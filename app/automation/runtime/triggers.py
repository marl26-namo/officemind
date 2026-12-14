"""The trigger manager: the one place that turns an event into a queued run.

A trigger never runs a workflow itself. It puts the run in the queue and returns
the run id, so the caller (a button, an HTTP handler, the clock) answers at once
and a worker does the work.

Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime

from .manager import ExecutionManager


class TriggerManager:
    def __init__(self, manager: ExecutionManager):
        self.manager = manager

    def manual(self, flow: dict, initial: dict | None = None, **kw) -> str:
        return self.manager.enqueue(flow, mode="manual", initial=initial, **kw)

    def webhook(self, flow: dict, payload: dict | None = None, **kw) -> str:
        return self.manager.webhook(flow, payload, **kw)

    def email(self, flow: dict, message: dict | None = None, **kw) -> str:
        return self.manager.email(flow, message, **kw)

    def schedule(self, flow: dict, node_id: str, now: datetime | None = None,
                 **kw) -> str | None:
        return self.manager.schedule(flow, node_id, now, **kw)

    def tick(self, flows: list[dict] | None = None, now: datetime | None = None) -> list[str]:
        return self.manager.tick(flows, now)
