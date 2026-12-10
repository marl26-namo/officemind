"""Runs the workflow executor off the UI thread so slow HTTP calls never freeze the window."""
from PySide6.QtCore import QThread, Signal

from ..services.executor import Executor


class RunWorker(QThread):
    step = Signal(dict)          # one finished step
    done = Signal(dict)          # the whole run's result

    def __init__(self, flow: dict, *, dry_run: bool, approvals, run_id: str, connections=None,
                 custom_lookup=None, parent=None):
        super().__init__(parent)
        self._executor = Executor(flow, dry_run=dry_run, approvals=approvals, run_id=run_id,
                                  connections=connections, custom_lookup=custom_lookup,
                                  on_step=lambda s: self.step.emit(
                                      {k: v for k, v in s.items() if k != "context"}),
                                  should_stop=self.isInterruptionRequested)

    def run(self) -> None:
        try:
            result = self._executor.run()
        except Exception as exc:                          # noqa: BLE001 - shown in the log
            result = {"status": "error", "steps": [], "error": str(exc), "finished": ""}
        self.done.emit(result)
