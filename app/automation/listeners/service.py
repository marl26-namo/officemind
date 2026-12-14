"""The automation service: every listener, the clock and the queue in one place.

This is the object a server runs. It starts the webhook server, the database
pollers, the folder watchers, the mailbox reader and the clock, and it stops them
again. The desktop app runs it beside the editor; a Raspberry Pi runs it alone with
``python -m app.automation.listeners``.

Responsibilities, in order:

* read the workflows and publish their triggers (the registry);
* detect events (the listeners);
* save and de-duplicate events and queue runs (the dispatcher and the queue);
* execute runs in background workers (the execution manager);
* report health for the monitoring screen (:meth:`status`).

Opening the editor does not start anything by itself: only ``active`` workflows
listen. A workflow is saved as ``draft``, and becomes live when a person activates
it.

Plain Python, no Qt.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

from ..runtime.manager import ExecutionManager
from ..runtime.store import ExecutionStore
from .database import DatabaseWatcher
from .dispatcher import EventDispatcher
from .files import FolderWatcher
from .mail import MailWatcher
from .registry import TriggerRegistry
from .webhooks import WebhookListener


class AutomationService:
    """Run every trigger of one workspace."""

    def __init__(self, workspace=None, manager: ExecutionManager | None = None, *,
                 store: ExecutionStore | None = None, host: str = "127.0.0.1",
                 port: int = 8766, webhooks: bool = True, mail=None, fetch=None,
                 workers: int = 2, tick: int = 20, poll: int = 30, mail_poll: int = 60,
                 file_poll: int = 10):
        self.workspace = workspace
        self.manager = manager
        self._own_store = False
        if store is None:
            store = manager.store if manager is not None else (
                ExecutionStore(store_path(workspace)))
            self._own_store = manager is None
        self.store = store
        self.registry = TriggerRegistry(workspace, store=store)
        self.dispatcher = EventDispatcher(store, self.registry, enqueue=self._queue)
        self.mail_watcher = MailWatcher(self.registry, self.dispatcher, mail=mail, fetch=fetch)
        self.database = DatabaseWatcher(self.registry, self.dispatcher, store=store,
                                        workspace=workspace)
        self.files = FolderWatcher(self.registry, self.dispatcher, store=store,
                                   workspace=workspace)
        self.webhooks = WebhookListener(self.registry, self.dispatcher, host=host, port=port) \
            if webhooks else None
        self.workers = max(1, int(workers))
        self.tick_seconds = max(1, int(tick))
        self.poll_seconds = max(2, int(poll))
        self.mail_seconds = max(5, int(mail_poll))
        self.file_seconds = max(2, int(file_poll))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self.started = ""
        self.last_error = ""
        self.last_tick: dict = {}

    # -- life cycle ------------------------------------------------------
    def start(self) -> "AutomationService":
        """Start the workers, the webhook server and the listener loops."""
        with self._lock:
            if self._thread is not None:
                return self
            if self.workspace is not None:
                self.registry.refresh()
            if self.manager is None:
                self.manager = self._make_manager()
            elif not getattr(self.manager, "_started", False):
                self.manager.start()
            if self.webhooks is not None and not self.webhooks.start():
                self.last_error = self.webhooks.error
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="officemind-automation")
            self._thread.start()
            self.started = datetime.now().isoformat(timespec="seconds")
            return self

    def _make_manager(self) -> ExecutionManager:
        if self.workspace is None:
            return ExecutionManager(db_path=store_path(None), workers=self.workers).start()
        try:
            from ..platform import Environment
            environment = Environment(self.workspace).run_values
        except Exception:                    # the queue still works without variables
            environment = None
        return ExecutionManager(self.workspace, workers=self.workers,
                                environment=environment).start()

    def stop(self) -> None:
        """Stop every listener and the workers. Running steps finish first."""
        with self._lock:
            self._stop.set()
            thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        if self.webhooks is not None:
            self.webhooks.stop()
        if self.manager is not None:
            try:
                self.manager.stop()
            except Exception:                # a stopped queue must not block a stop
                pass

    def close(self) -> None:
        self.stop()
        try:
            self.store.close()
        except Exception:
            pass

    # -- one round -------------------------------------------------------
    def tick(self, now: datetime | None = None) -> dict:
        """Check the clock, the database triggers and the folders once each."""
        result = {"started": [], "events": [], "errors": []}
        try:
            flows = self.registry.flows(live_only=True)
            if self.manager is not None:
                result["started"] = self.manager.tick(flows, now)
        except Exception as exc:             # noqa: BLE001 - kept for the status screen
            result["errors"].append(f"Clock: {exc}")
        for watcher, name in ((self.database, "Database"), (self.files, "Folder")):
            try:
                result["events"].extend(watcher.poll())
            except Exception as exc:         # noqa: BLE001
                result["errors"].append(f"{name}: {exc}")
            if watcher.last_error:
                result["errors"].append(watcher.last_error)
        self.last_tick = result
        return result

    def poll_mail(self) -> list[dict]:
        try:
            return self.mail_watcher.poll()
        except Exception as exc:             # noqa: BLE001
            self.last_error = f"Mail: {exc}"
            return []

    def _loop(self) -> None:
        counter = 0
        while not self._stop.wait(1):
            counter += 1
            try:
                if counter % self.tick_seconds == 0:
                    self.registry.refresh()
                    self.tick()
                if counter % self.file_seconds == 0:
                    self.files.poll()
                if counter % self.poll_seconds == 0:
                    self.database.poll()
                if counter % self.mail_seconds == 0:
                    self.mail_watcher.poll()
            except Exception as exc:         # noqa: BLE001 - the service must keep running
                self.last_error = str(exc)

    def refresh(self) -> list[dict]:
        """Read the workflows again, after a save or an activation change."""
        return self.registry.refresh()

    # -- queue -----------------------------------------------------------
    def _queue(self, flow: dict, sub: dict, initial: dict, event_id: str) -> str:
        if self.manager is None:
            raise RuntimeError("The execution queue is not running.")
        config = sub.get("config") or {}
        try:
            attempts = max(1, int(float(str(config.get("max_attempts") or 3))))
        except (TypeError, ValueError):
            attempts = 3
        return self.manager.enqueue(flow, mode=str(sub.get("kind") or "event"),
                                    initial=initial, max_attempts=attempts,
                                    event_id=event_id)

    # -- monitoring ------------------------------------------------------
    def listeners(self) -> list[dict]:
        """Every trigger of every workflow, with the reason it is or is not listening."""
        return self.registry.listeners()

    def status(self) -> dict:
        """Everything the monitoring screen shows, in one record."""
        queue = {}
        events = {}
        try:
            queue = self.store.stats()
        except Exception:
            pass
        try:
            events = self.store.event_counts()
        except Exception:
            pass
        alive = bool(self._thread is not None and self._thread.is_alive())
        subs = self.registry.subscriptions()
        worker_list = []
        if self.manager is not None:
            try:
                worker_list = self.manager.worker_status()
            except Exception:
                pass
        return {
            "running": alive,
            "started": self.started,
            "workers_detail": worker_list,
            "workers_online": sum(1 for w in worker_list if w.get("online")),
            "webhooks": {
                "running": bool(self.webhooks and self.webhooks.running),
                "address": self.webhooks.url("/") if self.webhooks else "",
                "port": self.webhooks.port if self.webhooks else 0,
                "routes": self.registry.routes(),
                "error": (self.webhooks.error if self.webhooks else ""),
            },
            "listeners": self.registry.listeners(),
            "counts": {
                "triggers": len(subs),
                "active": sum(1 for s in subs if s.get("active")),
                "paused": sum(1 for s in subs if not s.get("active")),
                "webhook": sum(1 for s in subs if s.get("kind") == "webhook"),
                "database": sum(1 for s in subs if s.get("kind") == "database"),
                "email": sum(1 for s in subs if s.get("kind") == "email"),
                "file": sum(1 for s in subs if s.get("kind") == "file"),
                "schedule": sum(1 for s in subs if s.get("kind") == "schedule"),
            },
            "queue": queue,
            "events": events,
            "workers": self.workers,
            "last_error": self.last_error or (self.webhooks.error if self.webhooks else ""),
        }

    def recent_events(self, limit: int = 50) -> list[dict]:
        try:
            return self.store.events(limit=limit)
        except Exception:
            return []


def store_path(workspace) -> str:
    if workspace is None:
        import tempfile
        from pathlib import Path
        return str(Path(tempfile.gettempdir()) / "officemind-executions.db")
    from pathlib import Path
    return str(Path(workspace.path) / "data" / "executions.db")


def wait_until(predicate, timeout: float = 10.0) -> bool:
    """Small helper for scripts and tests: wait for a condition."""
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


__all__ = ["AutomationService", "store_path", "wait_until"]
