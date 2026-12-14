"""The execution manager: one queue, several workers, one database.

The manager is the front door for every way a workflow can start:

* a person clicks Run (``enqueue``);
* a webhook arrives (``webhook``);
* a schedule is due (``tick``);
* an approval is answered (``enqueue`` with the saved input).

It owns the worker threads and the SQLite file. On start it recovers jobs whose
worker died, so a restart does not lose work. On stop it lets the running steps
finish and closes the database.

Plain Python, no Qt.
"""
from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from ...services import run_schedule
from .store import ExecutionStore
from .worker import Worker, wait_for

LIVE_STATUSES = ("active", "running")


def is_live(flow: dict | None) -> bool:
    """True when a workflow may start by itself.

    Only ``active`` and ``running`` workflows listen for events. ``draft``,
    ``paused`` and ``failed`` do not. A workflow saved before the status field
    existed counts as active, so an upgrade never stops working automations.
    """
    if not isinstance(flow, dict):
        return False
    return str(flow.get("status") or "active").strip().lower() in LIVE_STATUSES


class ExecutionManager:
    def __init__(self, workspace=None, *, db_path: str | Path | None = None,
                 workers: int = 2, services: dict | None = None, dry_run: bool = False,
                 poll: float = 0.1, lease: int = 60, timeout: float = 300.0,
                 runner=None, on_event=None, environment=None):
        if db_path is None:
            if workspace is not None:
                db_path = Path(workspace.path) / "data" / "executions.db"
            else:
                db_path = Path(tempfile.gettempdir()) / "officemind-executions.db"
        self.workspace = workspace
        self.store = ExecutionStore(db_path)
        self.services = dict(services or {})
        if workspace is not None:
            self.services.setdefault("workspace", workspace)
        # A dict or a callable: the values become {{env.NAME}} in every run.
        if environment is not None:
            self.services["environment"] = environment
        self.on_event = on_event or (lambda event: None)
        self.workers = [
            Worker(self.store, f"worker-{index + 1}", runner=runner,
                   services=self.services, dry_run=dry_run, poll=poll, lease=lease,
                   timeout=timeout, on_event=self.on_event)
            for index in range(max(1, int(workers)))
        ]
        self._started = False

    # -- life cycle ------------------------------------------------------
    def start(self) -> "ExecutionManager":
        if self._started:
            return self
        recovered = self.store.recover()
        if recovered:
            self.on_event({"event": "recovered", "count": recovered})
        for worker in self.workers:
            worker.start()
        self._started = True
        return self

    def stop(self) -> None:
        for worker in self.workers:
            worker.stop()
        for worker in self.workers:
            if worker.is_alive():
                worker.join(timeout=5)
        self._started = False

    def close(self) -> None:
        self.stop()
        self.store.close()

    def __enter__(self) -> "ExecutionManager":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    # -- starting runs ---------------------------------------------------
    def enqueue(self, flow: dict, *, mode: str = "manual", initial: dict | None = None,
                max_attempts: int = 3, priority: int = 0, parent_id: str = "",
                start_node: str = "", start_port: int = 0, event_id: str = "") -> str:
        return self.store.enqueue(flow, mode=mode, initial=initial,
                                  max_attempts=max_attempts, priority=priority,
                                  parent_id=parent_id, start_node=start_node,
                                  start_port=start_port, event_id=event_id)

    def webhook(self, flow: dict, payload: dict | None = None, **kw) -> str:
        return self.enqueue(flow, mode="webhook", initial=payload or {}, **kw)

    def email(self, flow: dict, message: dict | None = None, **kw) -> str:
        return self.enqueue(flow, mode="email", initial=message or {}, **kw)

    def schedule(self, flow: dict, node_id: str, now: datetime | None = None,
                 **kw) -> str | None:
        """Queue one scheduled run, once per minute."""
        moment = now or datetime.now()
        key = run_schedule.due_key(str(flow.get("id") or ""), node_id, moment)
        if not self.store.schedule_once(key):
            return None
        return self.enqueue(flow, mode="schedule", **kw)

    def tick(self, flows: list[dict] | None = None, now: datetime | None = None) -> list[str]:
        """Queue every live workflow whose schedule is due this minute.

        A paused, draft or failed workflow keeps its times but never starts. A flow
        with no status at all counts as live, because older files have none.
        """
        moment = now or datetime.now()
        started = []
        for flow in flows if flows is not None else self._flows():
            if not is_live(flow):
                continue
            for node in flow.get("nodes") or []:
                if node.get("type") != "schedule":
                    continue
                if not run_schedule.is_due(node.get("config") or {}, moment):
                    continue
                run_id = self.schedule(flow, str(node.get("id") or ""), moment)
                if run_id:
                    started.append(run_id)
        return started

    def _flows(self) -> list[dict]:
        if self.workspace is None:
            return []
        out = []
        for stem in self.workspace.flow_stems():
            try:
                flow = self.workspace.load_flow(stem)
            except Exception:                 # one bad file must not stop the clock
                continue
            if isinstance(flow, dict):
                out.append(flow)
        return out

    # -- control and reading --------------------------------------------
    def cancel(self, run_id: str) -> bool:
        return self.store.cancel(run_id)

    def status(self, run_id: str) -> dict | None:
        return self.store.get(run_id)

    def steps(self, run_id: str) -> list[dict]:
        return self.store.steps(run_id)

    def list(self, **kw) -> list[dict]:
        return self.store.list(**kw)

    def stats(self) -> dict:
        return self.store.stats()

    def worker_status(self) -> list[dict]:
        """Every worker that has run this queue, with its online state and job count."""
        return self.store.workers()

    def wait(self, run_id: str, timeout: float = 10.0) -> dict | None:
        return wait_for(self.store, run_id, timeout=timeout)
