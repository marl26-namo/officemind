"""One background worker: claim a job, run it, save the result.

Several workers can run in one process. Each one claims a different job from the
:class:`ExecutionStore`, so two workers never run the same job. A worker renews its
lease at every step; if the process dies, the lease expires and
:meth:`ExecutionStore.recover` puts the job back in the queue.

A failed run is retried with a short backoff until its attempt limit is reached.
A cancellation request stops the run after the step that is running now.

Plain Python, no Qt.
"""
from __future__ import annotations

import threading
import time

from .store import ExecutionStore


class Worker(threading.Thread):
    def __init__(self, store: ExecutionStore, name: str = "worker", *, runner=None,
                 services: dict | None = None, dry_run: bool = False,
                 poll: float = 0.1, lease: int = 60, timeout: float = 300.0,
                 on_event=None):
        super().__init__(name=name, daemon=True)
        self.store = store
        self.worker_name = name
        self.runner = runner
        self.services = dict(services or {})
        self.dry_run = dry_run
        self.poll = max(0.02, float(poll))
        self.lease = max(5, int(lease))
        # One run may not take longer than this. A long report or a slow service
        # needs a bigger limit; the default matches the usual step budget.
        self.timeout = max(0.1, float(timeout))
        self.on_event = on_event or (lambda event: None)
        self._halt = threading.Event()
        self._last_beat = 0.0

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        """Poll for jobs. A clean stop marks this worker offline for the screen."""
        try:
            self.store.register_worker(self.worker_name)
        except Exception:                                  # noqa: BLE001 - queue only
            pass
        try:
            while not self._halt.is_set():
                self._beat()
                job = self.store.claim(self.worker_name, lease_seconds=self.lease)
                if job is None:
                    self._halt.wait(self.poll)
                    continue
                self._run(job)
        finally:
            try:
                self.store.retire_worker(self.worker_name)
            except Exception:                              # noqa: BLE001
                pass

    def _beat(self) -> None:
        """Tell the monitoring screen this worker is alive, at most every 5 s."""
        moment = time.time()
        if moment - self._last_beat < 5:
            return
        self._last_beat = moment
        try:
            self.store.worker_beat(self.worker_name)
        except Exception:                                  # noqa: BLE001
            pass

    def _run(self, job: dict) -> None:
        run_id = job["id"]
        deadline = time.time() + self.timeout

        def on_step(step: dict) -> None:
            self.store.add_step(run_id, step)
            self.store.heartbeat(run_id, self.worker_name, lease_seconds=self.lease)

        def should_stop() -> bool:
            if self.store.cancel_requested(run_id):
                return True
            return time.time() > deadline

        try:
            if self.runner is not None:
                result = self.runner(job, on_step, should_stop)
            else:
                result = self._default(job, on_step, should_stop)
        except Exception as exc:                          # noqa: BLE001 - saved on the run
            result = {"status": "error", "error": str(exc) or exc.__class__.__name__,
                      "steps": []}
        if not isinstance(result, dict):
            result = {"status": "error", "error": "The worker returned no run record."}
        if time.time() > deadline and result.get("status") not in ("cancelled", "waiting"):
            result = {**result, "status": "timeout",
                      "error": f"The run passed its {self.timeout:g} second limit."}
            self.on_event({"event": "timeout", "run_id": run_id})
        if result.get("status") == "error" and int(job.get("attempts", 1)) < int(
                job.get("max_attempts", 1)):
            delay = min(60, 2 ** max(0, int(job.get("attempts", 1)) - 1))
            self.store.fail(run_id, str(result.get("error") or "The run failed."),
                            retry_delay=delay)
            self.on_event({"event": "retry", "run_id": run_id, "delay": delay})
            return
        self.store.finish(run_id, result)
        self.on_event({"event": "finished", "run_id": run_id,
                       "status": result.get("status", "")})

    def _default(self, job: dict, on_step, should_stop) -> dict:
        """Run the workflow in the job with the Phase 4 engine."""
        from ..engine.executor import WorkflowExecutor
        flow = job.get("payload") or {}
        initial = dict(job.get("initial") or {})
        # Environment variables are available to every step as {{env.NAME}}.
        env = self.services.get("environment")
        values = env() if callable(env) else env
        if values and "env" not in initial:
            initial["env"] = dict(values)
        executor = WorkflowExecutor(
            flow, dry_run=self.dry_run, run_id=job["id"], on_step=on_step,
            should_stop=should_stop, **{k: v for k, v in self.services.items()
                                        if k != "environment"})
        return executor.run(initial, start=str(job.get("start_node") or ""),
                            start_port=int(job.get("start_port") or 0))


def wait_for(store: ExecutionStore, run_id: str, *, timeout: float = 10.0) -> dict | None:
    """Wait until a run is no longer queued or running (for tests and the UI)."""
    end = time.time() + max(0.0, timeout)
    while time.time() < end:
        record = store.get(run_id)
        if record is None:
            return None
        if record["status"] not in ("queued", "retrying", "running"):
            return record
        time.sleep(0.02)
    return store.get(run_id)
