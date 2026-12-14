"""Executions: the run history with per-node detail, errors, retry and stop.

One screen answers "what happened?":

* every run, newest first, with a clear success or failed mark;
* each step with its own time and status;
* the input and the output of the step that was selected;
* the real error, for example "Permission denied — insufficient scopes";
* Retry, Retry from the failed step, Stop, and Test this step.

The data comes from :class:`app.automation.monitoring.ExecutionHistory`.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QComboBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ...automation.monitoring import ExecutionHistory, test_node
from ...services.workspace import Workspace
from ..icons import node_pixmap
from ..responsive import PageMargins
from ..widgets import Badge, Card, IconButton, PageHeader, label
from .logs import ElidedLabel

STATUS_TEXT = {"success": ("Succeeded", "ok"), "error": ("Failed", "err"),
               "running": ("Running", "warn"), "waiting": ("Waiting", "info"),
               "queued": ("Queued", "neutral"), "retrying": ("Retrying", "warn"),
               "cancelled": ("Cancelled", "neutral"), "stopped": ("Stopped", "warn")}
STEP_MARK = {"success": "✓", "skipped": "–", "error": "✗", "waiting": "…",
             "stopped": "■"}
FILTERS = ("All", "Succeeded", "Failed", "Running", "Waiting")


def _moment(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone()
    except (TypeError, ValueError):
        return None


def _when(text: str) -> str:
    moment = _moment(text)
    return moment.strftime("%d %b, %H:%M:%S") if moment else "—"


def _how_long(ms: int) -> str:
    if not ms:
        return "—"
    if ms < 1000:
        return f"{ms} ms"
    return f"{ms / 1000:.1f} s"


class RunsPage(QWidget):
    open_flow_requested = Signal(str)       # workflow id

    def __init__(self, workspace: Workspace | None = None, manager=None, automation=None):
        super().__init__()
        self.workspace = workspace
        self.manager = manager
        self.automation = automation
        self.history = ExecutionHistory(workspace)
        self._rows: list[dict] = []
        self._shown: list[dict] = []
        self._detail: dict | None = None
        self._step = -1
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(lambda: self.refresh(quiet=True))

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        PageMargins(self, root)
        root.setSpacing(14)
        self.head = PageHeader("Executions",
                               "What each run did, step by step, with the real error.")
        self.refresh_button = IconButton("refresh", "Refresh", "", 14)
        self.refresh_button.clicked.connect(lambda: self.refresh())
        self.head.add_action(self.refresh_button)
        root.addWidget(self.head)

        # The listeners: what makes a workflow start by itself, and what is paused.
        self.trigger_card = Card(0, 0)
        self.trigger_card.body.addWidget(label("Triggers", "fieldLabel"))
        self.trigger_list = QListWidget()
        self.trigger_list.setMaximumHeight(96)
        self.trigger_card.body.addWidget(self.trigger_list)
        self.trigger_note = label("", "caption", True)
        self.trigger_card.body.addWidget(self.trigger_note)
        root.addWidget(self.trigger_card)

        # The workers that run the queue: online state, live jobs and the last beat.
        self.worker_card = Card(0, 0)
        self.worker_card.body.addWidget(label("Workers", "fieldLabel"))
        self.worker_list = QListWidget()
        self.worker_list.setMaximumHeight(96)
        self.worker_card.body.addWidget(self.worker_list)
        self.worker_note = label("", "caption", True)
        self.worker_card.body.addWidget(self.worker_note)
        self.worker_card.hide()
        root.addWidget(self.worker_card)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.currentIndexChanged.connect(lambda _: self._fill_table())
        bar.addWidget(self.filter)
        self.search = QLineEdit(placeholderText="Search workflow or run id…")
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(lambda _: self._fill_table())
        bar.addWidget(self.search)
        self.auto = QCheckBox("Auto refresh")
        self.auto.toggled.connect(self._auto_toggled)
        bar.addWidget(self.auto)
        bar.addStretch()
        self.count = label("", "caption")
        bar.addWidget(self.count)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.body_layout = body
        card = Card(0, 0)
        self.table = self._build_table()
        card.body.addWidget(self.table)
        self.empty = label("No runs yet. Run a workflow and it will appear here.", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(0, 30, 0, 30)
        self.empty.hide()
        card.body.addWidget(self.empty)
        body.addWidget(card, 1)
        body.addWidget(self._build_detail())
        root.addLayout(body, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 960
        self.body_layout.setDirection(QBoxLayout.Direction.TopToBottom if compact
                                      else QBoxLayout.Direction.LeftToRight)
        self.detail_panel.setMinimumWidth(0 if compact else 320)
        self.detail_panel.setMaximumWidth(16777215 if compact else 460)

    # ------------------------------------------------------------ table
    def _build_table(self) -> QTableWidget:
        heads = ["Workflow", "Status", "Started", "Finished", "Duration", "Mode", "Run"]
        t = QTableWidget(0, len(heads))
        t.setHorizontalHeaderLabels(heads)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h = t.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 110), (2, 140), (3, 140), (4, 90), (5, 80), (6, 120)):
            h.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            t.setColumnWidth(column, width)
        t.currentCellChanged.connect(lambda row, *_: self._open_row(row))
        return t

    def _build_detail(self) -> QFrame:
        panel = Card(16, 8)
        panel.setMinimumWidth(320)
        panel.setMaximumWidth(460)
        self.detail_panel = panel
        title_row = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.d_title = label("Run details", "h2")
        self.d_meta = label("Select a run to see its steps.", "caption")
        titles.addWidget(self.d_title)
        titles.addWidget(self.d_meta)
        title_row.addLayout(titles, 1)
        self.d_badge = Badge("", "neutral")
        self.d_badge.hide()
        title_row.addWidget(self.d_badge, 0, Qt.AlignmentFlag.AlignTop)
        panel.body.addLayout(title_row)

        self.d_error = label("", "error", True)
        self.d_error.hide()
        panel.body.addWidget(self.d_error)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.retry_button = IconButton("refresh", "Retry", "outline", 13,
                                       "Run the same workflow and input again")
        self.retry_button.clicked.connect(lambda: self._retry(False))
        self.retry_step_button = IconButton("play", "From failed step", "", 13,
                                            "Start again at the step that failed")
        self.retry_step_button.clicked.connect(lambda: self._retry(True))
        self.stop_button = IconButton("stop", "Stop", "danger", 13,
                                      "Stop this run after the current step")
        self.stop_button.clicked.connect(self._stop)
        for button in (self.retry_button, self.retry_step_button, self.stop_button):
            buttons.addWidget(button)
        buttons.addStretch()
        panel.body.addLayout(buttons)

        panel.body.addWidget(label("STEPS", "section"))
        self.steps = QListWidget()
        self.steps.setMaximumHeight(210)
        self.steps.currentRowChanged.connect(self._open_step)
        panel.body.addWidget(self.steps)

        self.tabs = QTabWidget()
        self.input_view = self._text_view()
        self.output_view = self._text_view()
        self.error_view = self._text_view()
        self.log_view = self._text_view()
        self.tabs.addTab(self.input_view, "Input")
        self.tabs.addTab(self.output_view, "Output")
        self.tabs.addTab(self.error_view, "Error")
        self.tabs.addTab(self.log_view, "Logs")
        panel.body.addWidget(self.tabs, 1)
        self.test_button = IconButton("bolt", "Test this step", "", 13,
                                      "Run this step alone with sample data")
        self.test_button.clicked.connect(self._test_step)
        self.test_button.setEnabled(False)
        panel.body.addWidget(self.test_button)
        return panel

    @staticmethod
    def _text_view() -> QPlainTextEdit:
        view = QPlainTextEdit(objectName="LogView")
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        return view

    # ------------------------------------------------------------ data
    def set_workspace(self, workspace: Workspace | None, manager=None) -> None:
        try:
            self.history.close()
        except Exception:                     # a closed store must not block a switch
            pass
        self.workspace = workspace
        self.manager = manager
        self.history = ExecutionHistory(workspace)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh(quiet=True)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _auto_toggled(self, on: bool) -> None:
        if on:
            self.timer.start()
        else:
            self.timer.stop()

    def _fill_triggers(self) -> None:
        """List the triggers of every workflow and say why one is not listening."""
        self.trigger_list.clear()
        rows = []
        if self.automation is not None:
            try:
                rows = self.automation.listeners()
            except Exception:                 # a stopped service shows nothing
                rows = []
        elif self.manager is not None:
            try:
                rows = [{"flow": row.get("flow_name", ""), "kind": row.get("kind", ""),
                         "detail": row.get("detail", ""), "status": row.get("status", "")}
                        for row in self.manager.store.subscriptions()]
            except Exception:
                rows = []
        if not rows:
            self.trigger_list.addItem("No trigger yet. A workflow starts by itself when it "
                                      "has a trigger and is active.")
            self.trigger_note.setText("")
            return
        active = 0
        for row in rows:
            listening = row.get("status") == "active"
            active += 1 if listening else 0
            mark = "●" if listening else "○"
            self.trigger_list.addItem(
                f"{mark}  {row.get('flow', '')}  ·  {row.get('kind', '')}  ·  "
                f"{row.get('detail', '')}" + ("" if listening else "   (paused)"))
        note = f"{active} of {len(rows)} trigger(s) listening."
        status = getattr(self.automation, "status", None)
        if callable(status):
            try:
                webhooks = status().get("webhooks") or {}
                if webhooks.get("running"):
                    note += f"  Webhooks: {webhooks.get('address', '')}"
                elif webhooks.get("error"):
                    note += f"  {webhooks['error']}"
            except Exception:
                pass
        self.trigger_note.setText(note)

    def _workers(self) -> list[dict]:
        """The workers of the queue, from the service or from the manager."""
        if self.automation is not None and hasattr(self.automation, "status"):
            try:
                return list(self.automation.status().get("workers_detail") or [])
            except Exception:
                return []
        if self.manager is not None and hasattr(self.manager, "worker_status"):
            try:
                return list(self.manager.worker_status())
            except Exception:
                return []
        return []

    def _fill_workers(self) -> None:
        """Show every worker: online or not, its live jobs and its last beat."""
        rows = self._workers()
        self.worker_list.clear()
        self.worker_card.setVisible(bool(rows))
        if not rows:
            self.worker_note.setText("")
            return
        online = 0
        for row in rows:
            live = bool(row.get("online"))
            online += 1 if live else 0
            running = int(row.get("running") or 0)
            beat = _when(row.get("last_beat") or "")
            self.worker_list.addItem(
                f"{'●' if live else '○'}  {row.get('name') or 'worker'}  ·  "
                f"{running} running  ·  last beat {beat}")
        self.worker_note.setText(
            f"{online} of {len(rows)} worker{'s' if len(rows) != 1 else ''} online.")

    def refresh(self, quiet: bool = False) -> None:
        if not quiet:
            self.head.sub_label.setText(
                "What each run did, step by step, with the real error.")
        try:
            self._fill_triggers()
        except Exception:                     # the trigger list must not hide the runs
            pass
        try:
            self._fill_workers()
        except Exception:                     # the worker list must not hide the runs
            pass
        try:
            self._rows = self.history.list_runs(limit=300)
        except Exception as exc:              # a damaged database must not close the page
            self._rows = []
            self.head.sub_label.setText(f"The execution history could not be read: {exc}")
        self._fill_table(quiet=quiet)

    def _wanted_status(self) -> str:
        return {"All": "", "Succeeded": "success", "Failed": "error",
                "Running": "running", "Waiting": "waiting"}[self.filter.currentText()]

    def _fill_table(self, quiet: bool = False) -> None:
        needle = self.search.text().strip().lower()
        status = self._wanted_status()
        rows = [r for r in self._rows
                if (not status or r.get("status") == status)
                and (not needle or needle in f"{r.get('flow', '')} {r['id']}".lower())]
        self._shown = rows
        t = self.table
        t.blockSignals(True)
        t.clearContents()
        t.setRowCount(len(rows))
        for index, run in enumerate(rows):
            t.setRowHeight(index, 50)
            for column in range(t.columnCount()):
                t.setItem(index, column, QTableWidgetItem(""))
            t.setIndexWidget(t.model().index(index, 0),
                             self._cell(ElidedLabel(run.get("flow") or "Workflow", "h3")))
            text, tone = STATUS_TEXT.get(run.get("status"), (run.get("status", ""), "neutral"))
            t.setIndexWidget(t.model().index(index, 1), self._cell(Badge(text, tone)))
            t.setIndexWidget(t.model().index(index, 2),
                             self._cell(label(_when(run.get("started")), "muted")))
            t.setIndexWidget(t.model().index(index, 3),
                             self._cell(label(_when(run.get("finished")), "muted")))
            t.setIndexWidget(t.model().index(index, 4),
                             self._cell(label(_how_long(int(run.get("duration_ms") or 0)),
                                              "muted")))
            t.setIndexWidget(t.model().index(index, 5),
                             self._cell(label(str(run.get("mode") or "—"), "caption")))
            t.setIndexWidget(t.model().index(index, 6),
                             self._cell(label(run.get("id", ""), "caption")))
        keep = self._detail["run"]["id"] if self._detail else ""
        selected = next((i for i, run in enumerate(rows) if run["id"] == keep), -1)
        if selected < 0 and rows:
            selected = 0
        if selected >= 0:
            t.selectRow(selected)
            t.setCurrentCell(selected, 0)
        t.blockSignals(False)
        t.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.count.setText(f"{len(rows)} run{'s' if len(rows) != 1 else ''}")
        if selected >= 0:
            self._load(rows[selected]["id"])
        else:
            self._clear_detail()

    @staticmethod
    def _cell(widget: QWidget) -> QWidget:
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(8, 0, 8, 0)
        row.addWidget(widget, 1)
        return host

    def _open_row(self, row: int) -> None:
        if 0 <= row < len(self._shown):
            self._load(self._shown[row]["id"])

    # ------------------------------------------------------------ detail
    def _clear_detail(self) -> None:
        self._detail, self._step = None, -1
        self.d_title.setText("Run details")
        self.d_meta.setText("Select a run to see its steps.")
        self.d_badge.hide()
        self.d_error.hide()
        self.steps.clear()
        for view in (self.input_view, self.output_view, self.error_view, self.log_view):
            view.clear()
        self._sync_buttons()

    def _load(self, run_id: str) -> None:
        try:
            detail = self.history.detail(run_id)
        except KeyError:
            self._clear_detail()
            return
        self._detail = detail
        run = detail["run"]
        self.d_title.setText(run.get("flow") or "Workflow")
        self.d_meta.setText(f"{run['id']}  ·  {run.get('mode', '')}  ·  "
                            f"{_now_text(run)}  ·  {_how_long(run.get('duration_ms') or 0)}")
        text, tone = STATUS_TEXT.get(run.get("status"), (run.get("status", ""), "neutral"))
        self.d_badge.set_tone(tone, text)
        self.d_badge.show()
        first_error = detail["errors"][0] if detail["errors"] else None
        if first_error:
            error = first_error.get("error") or {}
            self.d_error.setText(f"{error.get('title') or 'A step failed'}\n"
                                 f"{error.get('message') or ''}\n"
                                 f"{(error.get('hint') or '')}".strip())
            self.d_error.show()
        else:
            self.d_error.hide()
        self.steps.clear()
        for index, step in enumerate(detail["steps"]):
            mark = STEP_MARK.get(str(step.get("status")), "•")
            item = QListWidgetItem(f"{mark}  {index + 1}. {step.get('name') or 'Step'}"
                                   f"    {_how_long(int(step.get('duration_ms') or 0))}")
            item.setToolTip(step.get("error_text") or step.get("note") or "")
            item.setData(Qt.ItemDataRole.UserRole, index)
            icon = node_pixmap(str(step.get("type") or ""), 18)
            if not icon.isNull():
                item.setIcon(icon)
            self.steps.addItem(item)
        self._show_logs()
        self._sync_buttons()
        if detail["steps"]:
            self.steps.setCurrentRow(0)
        else:
            self._step = -1
            self._show_step(None)

    def _open_step(self, row: int) -> None:
        if self._detail is None or row < 0 or row >= len(self._detail["steps"]):
            self._show_step(None)
            return
        self._step = row
        self._show_step(self._detail["steps"][row])
        self._sync_buttons()

    def _show_step(self, step: dict | None) -> None:
        if step is None:
            self.input_view.setPlainText("Select a step to see what it received.")
            self.output_view.setPlainText("")
            self.error_view.setPlainText("")
            return
        self.input_view.setPlainText(step.get("input_text") or "(no input)")
        self.output_view.setPlainText(step.get("output_text") or "(no output)")
        error = step.get("error") or {}
        if error.get("title"):
            self.error_view.setPlainText(
                f"{error['title']}\n\n{error.get('message') or ''}\n\n"
                f"{error.get('hint') or ''}".strip())
            self.tabs.setCurrentIndex(2)
        else:
            self.error_view.setPlainText(step.get("note") or "This step did not fail.")

    def _show_logs(self) -> None:
        if self._detail is None:
            self.log_view.clear()
            return
        lines = []
        for entry in self._detail["logs"]:
            parts = [str(entry.get("time") or ""), str(entry.get("event") or "")]
            for key in ("flow", "mode", "node_id", "status", "note"):
                if entry.get(key):
                    parts.append(str(entry[key]))
            if entry.get("duration_ms"):
                parts.append(_how_long(int(entry["duration_ms"])))
            lines.append("  ".join(parts))
        self.log_view.setPlainText("\n".join(lines))

    def _sync_buttons(self) -> None:
        run = (self._detail or {}).get("run") or {}
        can_control = self.manager is not None and bool(run)
        running = run.get("status") in ("running", "queued", "retrying")
        self.retry_button.setEnabled(can_control and bool(
            (self._detail or {}).get("run")))
        self.retry_step_button.setEnabled(can_control and bool(
            (self._detail or {}).get("errors")))
        self.stop_button.setEnabled(can_control and running)
        self.stop_button.setVisible(running)
        self.test_button.setEnabled(self._detail is not None and self._step >= 0
                                    and bool(self._payload()))

    # ------------------------------------------------------------ actions
    def _payload(self) -> dict:
        """The saved workflow of the selected run, when this run keeps one."""
        run = ((self._detail or {}).get("run") or {})
        if not run.get("id"):
            return {}
        record = self.history.store.get(run["id"]) if run.get("source") == "queue" else None
        if record:
            return record.get("payload") or {}
        for saved in self.history._legacy_records():
            if saved.get("id") == run["id"]:
                return saved.get("payload") or {}
        return {}

    def _retry(self, from_failed: bool) -> None:
        run = ((self._detail or {}).get("run") or {})
        if not run or self.manager is None:
            return
        try:
            new_id = self.history.retry(run["id"], self.manager, from_failed_step=from_failed)
        except Exception as exc:                     # noqa: BLE001 - shown to the person
            QMessageBox.warning(self, "Retry run", f"The run was not queued.\n\n{exc}")
            return
        self.head.sub_label.setText(f"Queued a new run: {new_id}")
        QTimer.singleShot(600, lambda: self.refresh(quiet=True))

    def _stop(self) -> None:
        run = ((self._detail or {}).get("run") or {})
        if not run or self.manager is None:
            return
        if not self.history.stop(run["id"], self.manager):
            QMessageBox.information(self, "Stop run",
                                    "This run has already finished.")
        QTimer.singleShot(600, lambda: self.refresh(quiet=True))

    def _test_step(self) -> None:
        if self._detail is None or self._step < 0:
            return
        payload = self._payload()
        step = self._detail["steps"][self._step]
        node_id = str(step.get("node_id") or "")
        if not payload or not node_id:
            return
        try:
            result = test_node(payload, node_id)
        except Exception as exc:                     # noqa: BLE001 - shown to the person
            self.tabs.setCurrentIndex(2)
            self.error_view.setPlainText(f"The step was not tested: {exc}")
            return
        self.output_view.setPlainText(result.get("output_text") or "(no output)")
        if result.get("status") == "error":
            error = result.get("error") or {}
            self.error_view.setPlainText(
                f"{error.get('title') or 'The step failed'}\n\n{error.get('message') or ''}\n\n"
                f"{error.get('hint') or ''}".strip())
            self.tabs.setCurrentIndex(2)
        else:
            self.error_view.setPlainText("The step succeeded in a test run. "
                                         "A test sends no real request.")
            self.tabs.setCurrentIndex(1)

    def refresh_theme(self):
        self.refresh(quiet=True)


def _now_text(run: dict) -> str:
    started = _moment(run.get("started") or "")
    return started.strftime("%d %b %Y, %H:%M") if started else "—"
