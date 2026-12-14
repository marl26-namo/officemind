"""The background mail and clock service that runs while the app is open.

One background thread stays alive for the whole session. It ticks
:class:`app.services.auto_runner.AutoRunner` every 20 seconds, so:

* a due schedule starts a **live** run (real mail, real documents, real approvals);
* the project mailbox is read for ``APPROVE ap_xxx`` / ``REJECT ap_xxx`` answers;
* an approved request carries the work on to the next step, such as the email.

The window never freezes, because no step ever runs on the UI thread. If one tick
fails, the thread keeps going and reports the problem as a note.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from ..agents import channels
from ..services import ai, ai_tools, tool_chat
from ..services.auto_runner import AutoRunner

CHECK_EVERY_MS = 20_000


class SchedulerWorker(QThread):
    """The long-lived service thread: tick, wait, tick again, until the app closes."""

    done = Signal(dict)

    def __init__(self, workspace, agent_runner=None, interval_ms: int = CHECK_EVERY_MS,
                 parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.agent_runner = agent_runner
        self.interval_ms = max(1_000, int(interval_ms))

    def run(self) -> None:
        interval = self.interval_ms
        while not self.isInterruptionRequested():
            result = self._tick()
            self.done.emit(result)
            # Sleep in short parts, so a close request is answered at once.
            waited = 0
            while waited < interval and not self.isInterruptionRequested():
                self.msleep(250)
                waited += 250

    def _tick(self) -> dict:
        try:
            runner = AutoRunner(self.workspace,
                                mail=channels.load_from_workspace(self.workspace),
                                agent_runner=self.agent_runner)
            return runner.tick()
        except Exception as exc:              # noqa: BLE001 - shown as a note, never a crash
            return {"ran": [], "errors": [str(exc)], "notes": []}


class Scheduler(QObject):
    """Starts and stops the background service, and passes its notes to the window."""

    ticked = Signal(dict)

    def __init__(self, workspace, *, interval_ms: int = CHECK_EVERY_MS, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.interval_ms = interval_ms
        self._worker: SchedulerWorker | None = None
        self._answers = None            # the page that the email buttons open
        self.service = None             # set when the OfficeMind Service is running

    def start(self) -> None:
        if self.workspace is None:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        service = self._running_service()
        if service is not None:
            # The service is the one writer: the window must not run a second engine.
            self.service = service
            self.ticked.emit({"ran": [], "notes": [
                f"OfficeMind Service is running (port {service.port}). It runs the flows "
                "and the approvals, so this window does not repeat that work."],
                "errors": []})
            return
        self._worker = SchedulerWorker(self.workspace, agent_runner=self._agent_runner,
                                       interval_ms=self.interval_ms, parent=self)
        self._worker.done.connect(self.ticked)
        self._worker.start()
        self._start_answers()

    def _running_service(self):
        """The service of this project, or None when this window must do the work."""
        try:
            from ..services.service_api import running_service

            return running_service(self.workspace)
        except Exception:                 # noqa: BLE001 - the window still works alone
            return None

    def _start_answers(self) -> None:
        """Serve the page the email buttons open, so a click writes to the database."""
        from ..services import approval_links

        address = approval_links.answer_for_workspace(self.workspace)
        if not address or address.lower().startswith("https://"):
            return                      # online approvals are served by web/
        self._answers = approval_links.AnswerServer(self.workspace, address,
                                                   on_answer=self._follow_up)
        if not self._answers.start():
            self.ticked.emit({"ran": [], "notes": [], "errors": [self._answers.error]})

    def _follow_up(self) -> None:
        """A button was clicked: send the next step at once, and tell the window."""
        result = {"ran": [], "notes": [], "errors": []}
        runner = AutoRunner(self.workspace,
                            mail=channels.load_from_workspace(self.workspace),
                            agent_runner=self._agent_runner)
        try:
            runner.notify_decisions(result)
            runner.notify_next_approver(result)
            runner.resume_decided(result)
        except Exception as exc:              # noqa: BLE001 - shown as a note
            result["errors"].append(str(exc))
        self.ticked.emit(result)

    def stop(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait(3000)
        answers, self._answers = self._answers, None
        if answers is not None:
            answers.stop()

    def _agent_runner(self, text: str, provider_id: str, context: dict) -> dict:
        provider = provider_id or ai.default_provider_id()
        if not provider:
            raise ValueError("No AI provider is set up. Add one under Integrations → Add → AI provider.")
        role = str((context or {}).get("owner_position") or "")
        chat = tool_chat.ToolChat(provider, ai_tools.Toolbox(self.workspace, role=role),
                                  autonomous=True)
        return chat.send(text)
