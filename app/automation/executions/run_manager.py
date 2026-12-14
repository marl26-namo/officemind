"""Start, follow and stop workflow runs.

One place owns every run: it makes the run record, gives the executor its services,
collects the steps, saves the result in the run history, and can be asked to stop a
run that is still going. A run can be synchronous (the caller waits) or in the
background (the UI stays responsive).

Plain Python, no Qt. A Qt window can wrap a background run in a thread of its own.
"""
from __future__ import annotations

import threading
import time

from ...services.datastore import new_id
from ..engine.executor import WorkflowExecutor
from .execution_logger import ExecutionLogger
from .step_manager import StepManager


class RunHandle:
    """One run that the manager knows about."""

    def __init__(self, run_id: str, flow_id: str, flow_name: str, mode: str, dry_run: bool):
        self.run_id, self.flow_id, self.flow_name = run_id, flow_id, flow_name
        self.mode, self.dry_run = mode, dry_run
        self.status = "running"
        self.result: dict | None = None
        self.error = ""
        self.started = time.time()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def stop(self) -> None:
        """Ask the run to stop after the step that is running now."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for a background run to finish. True when it has finished."""
        if self._thread is not None:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True

    def as_dict(self) -> dict:
        return {"run_id": self.run_id, "flow_id": self.flow_id, "flow": self.flow_name,
                "mode": self.mode, "status": self.status, "dry_run": self.dry_run,
                "error": self.error, "steps": len((self.result or {}).get("steps") or [])}

    def __repr__(self) -> str:                    # pragma: no cover - debugging aid
        return f"<RunHandle {self.run_id} {self.status}>"


class RunManager:
    def __init__(self, run_store=None, *, registry=None, log_folder=None):
        self.run_store = run_store
        self.registry = registry
        self.log_folder = log_folder
        self._handles: dict[str, RunHandle] = {}
        self._lock = threading.RLock()

    # -- starting
    def start(self, flow: dict, *, mode: str = "manual", dry_run: bool = True,
              initial: dict | None = None, start: str = "", start_port: int | None = 0,
              background: bool = False, on_step=None, log_path=None, **services) -> RunHandle:
        """Run one workflow now, in this thread or in the background."""
        record = None
        if self.run_store is not None:
            record = self.run_store.start(flow, mode)
            run_id = record["id"]
        else:
            run_id = new_id("run")
        handle = RunHandle(run_id, str(flow.get("id") or ""), str(flow.get("name") or ""),
                           mode, dry_run)
        if log_path is None and self.log_folder is not None:
            log_path = f"{self.log_folder}/{run_id}.jsonl"
        logger = ExecutionLogger(run_id, log_path)
        steps = StepManager()
        steps.add_listener(logger.step)
        if on_step is not None:
            steps.add_listener(on_step)

        def work():
            self._execute(handle, flow, record, steps, logger, dry_run=dry_run,
                          initial=initial, start=start, start_port=start_port,
                          **services)

        with self._lock:
            self._handles[run_id] = handle
        if background:
            thread = threading.Thread(target=work, name=f"workflow-{run_id}", daemon=True)
            handle._thread = thread           # noqa: SLF001 - the handle owns its thread
            thread.start()
        else:
            work()
        return handle

    def _execute(self, handle: RunHandle, flow: dict, record: dict | None, steps: StepManager,
                 logger: ExecutionLogger, *, dry_run: bool, initial: dict | None,
                 start: str, start_port: int | None, **services) -> None:
        started = time.time()
        logger.event("started", flow_id=handle.flow_id, mode=handle.mode, dry_run=dry_run)
        try:
            executor = WorkflowExecutor(
                flow, registry=self.registry, dry_run=dry_run, run_id=handle.run_id,
                on_step=steps.record, should_stop=handle._stop.is_set,  # noqa: SLF001
                **services)
            result = executor.run(initial, start=start, start_port=start_port)
        except Exception as exc:                       # noqa: BLE001 - saved on the run record
            result = {"run_id": handle.run_id, "flow_id": handle.flow_id, "status": "error",
                      "steps": steps.steps, "node_status": {},
                      "error": str(exc) or exc.__class__.__name__,
                      "finished": "", "duration_ms": int((time.time() - started) * 1000)}
        handle.result, handle.status = result, str(result.get("status") or "error")
        handle.error = str(result.get("error") or "")
        logger.finish(result)
        if self.run_store is not None and record is not None:
            saved = dict(record)
            saved.update(status=handle.status, steps=result.get("steps") or [],
                         node_status=result.get("node_status") or {},
                         finished=result.get("finished", ""), error=handle.error)
            self.run_store.save(saved)

    # -- following
    def get(self, run_id: str) -> RunHandle | None:
        with self._lock:
            return self._handles.get(run_id)

    def active(self) -> list[RunHandle]:
        with self._lock:
            return [h for h in self._handles.values() if h.status == "running"]

    def is_running(self, flow_id: str) -> bool:
        return any(h.flow_id == str(flow_id) for h in self.active())

    def cancel(self, run_id: str) -> bool:
        """Ask a run to stop. True when a run with this id is still going."""
        handle = self.get(run_id)
        if handle is None or handle.status != "running":
            return False
        handle.stop()
        return True

    def cancel_flow(self, flow_id: str) -> int:
        stopped = 0
        for handle in self.active():
            if handle.flow_id == str(flow_id):
                handle.stop()
                stopped += 1
        return stopped

    def forget(self, run_id: str) -> None:
        with self._lock:
            self._handles.pop(run_id, None)
