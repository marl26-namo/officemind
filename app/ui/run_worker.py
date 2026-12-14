"""Runs a workflow off the UI thread so slow HTTP calls never freeze the window.

The work is done by the Phase 1 engine (``app.automation``). A person can still stop
the run: the thread's interruption request becomes the engine's stop signal.
"""
from PySide6.QtCore import QThread, Signal

from ..automation import WorkflowExecutor


class RunWorker(QThread):
    step = Signal(dict)          # one finished step
    done = Signal(dict)          # the whole run's result

    def __init__(self, flow: dict, *, dry_run: bool, approvals, run_id: str, connections=None,
                 custom_lookup=None, mail=None, workspace=None, agent_runner=None,
                 initial: dict | None = None, parent=None):
        super().__init__(parent)
        self._initial = dict(initial or {})
        self._executor = WorkflowExecutor(
            flow, dry_run=dry_run, approvals=approvals, run_id=run_id,
            connections=connections, custom_lookup=custom_lookup, mail=mail,
            workspace=workspace, agent_runner=agent_runner,
            on_step=lambda s: self.step.emit(s),
            should_stop=self.isInterruptionRequested)

    def run(self) -> None:
        try:
            result = self._executor.run(self._initial)
        except Exception as exc:                          # noqa: BLE001 - shown in the log
            result = {"status": "error", "steps": [], "error": str(exc), "finished": ""}
        self.done.emit(result)

    def stop(self) -> None:
        """Stop the run after the step that is running now."""
        self._executor.stop()
        self.requestInterruption()
