"""Decide which scheduled workflows are due, and start them.

The clock itself (``app.ui.scheduler``) calls ``tick`` once a minute. This class does
the workflow part: read each Schedule trigger, ask ``run_schedule`` if it is due now,
run each one only once per minute, and never start a second run of the same workflow
while the first one is still going.

Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from ...services import node_config as nc
from ...services import run_schedule


class WorkflowScheduler:
    def __init__(self, runner: Callable[[dict], object] | None = None,
                 is_running: Callable[[str], bool] | None = None,
                 keep: int = 2000):
        self.runner = runner
        self.is_running = is_running or (lambda flow_id: False)
        self.keep = max(10, int(keep))
        self._fired: dict[str, None] = {}           # insertion order, trimmed

    # -- reading
    @staticmethod
    def schedule_nodes(flow: dict) -> list[dict]:
        return [n for n in (flow or {}).get("nodes") or [] if n.get("type") == "schedule"]

    def due(self, flow: dict, now: datetime | None = None) -> list[dict]:
        """The Schedule triggers of this workflow that are due at ``now``."""
        if not isinstance(flow, dict):
            return []
        moment = now or datetime.now()
        items = []
        for node in self.schedule_nodes(flow):
            config = nc.ensure_config("schedule", node.get("config"))
            if not run_schedule.is_due(config, moment):
                continue
            key = run_schedule.due_key(str(flow.get("id") or ""), str(node.get("id") or ""), moment)
            if key in self._fired:
                continue
            items.append({"flow": flow, "node": node, "config": config, "key": key})
        return items

    # -- running
    def tick(self, flows, now: datetime | None = None) -> list[dict]:
        """Start every workflow that is due. Returns what happened, for the log."""
        handled = []
        for flow in flows or []:
            for item in self.due(flow, now):
                self._remember(item["key"])
                if item["config"].get("skip_if_running", True) and \
                        self.is_running(str(flow.get("id") or "")):
                    handled.append({**item, "started": False, "reason": "already running"})
                    continue
                if self.runner is not None:
                    self.runner(flow)
                handled.append({**item, "started": True, "reason": ""})
        return handled

    def _remember(self, key: str) -> None:
        self._fired[key] = None
        while len(self._fired) > self.keep:
            oldest = next(iter(self._fired))
            self._fired.pop(oldest, None)

    def forget(self) -> None:
        """Forget which minutes started, for example after a settings change."""
        self._fired.clear()
