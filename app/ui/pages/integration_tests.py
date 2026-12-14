"""Connection tests: try an integration before a workflow uses it.

Pick a saved integration, pick a test (collect a payment, sign in, list tools,
read a balance, reach a database), type your own inputs and read the answer of the
real system step by step. Nothing is added to a workflow until the test passes.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFormLayout, QHBoxLayout, QLineEdit, QMenu, QMessageBox,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from ...services.google_sign_in import parse_scopes
from ...services.integration_tests import (
    PRESETS, actions_for_test, default_action, request_snippet, run_test,
)
from ...services.integrations import IntegrationError
from ..google_sign_in_dialog import sign_in_with_google
from ..integration_hub import get_hub
from ..responsive import PageMargins
from ..widgets import (
    Badge, Card, IconButton, IconLabel, PageHeader, label, scrolled,
)
from .integration_dialog import add_integration_flow


class TestWorker(QThread):
    """Runs one test off the UI thread so a slow system never freezes the window."""

    done = Signal(dict)

    def __init__(self, plan: dict, transport=None, parent=None):
        super().__init__(parent)
        self.plan, self.transport = plan, transport

    def run(self) -> None:
        try:
            result = run_test(**self.plan, transport=self.transport)
        except Exception as exc:                          # noqa: BLE001 - shown on the page
            result = {"ok": False, "label": "", "steps": [
                {"name": "Run the test", "ok": False,
                 "detail": f"{exc.__class__.__name__}: {exc}"}], "answer": ""}
        self.done.emit(result)


class IntegrationTestPage(QWidget):
    def __init__(self):
        super().__init__()
        self.hub = get_hub()
        self.transport = None            # tests inject a fake transport here
        self.worker: TestWorker | None = None

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(18)

        head = PageHeader(
            "Test connections",
            "Try a saved integration here — a payment, a sign-in, a query — and read the "
            "system's answer, step by step, before a workflow uses it.")
        self.preset_button = IconButton("plus", "Add from a preset", "primary", 14,
                                        "Start from PayChangu, Airtel Money, TNM Mpamba, "
                                        "a bank, IFMIS, Sage Intacct, Sage Pastel, "
                                        "Google Sheets, QuickBooks and more")
        self.preset_menu = QMenu(self)
        for preset in PRESETS:
            self.preset_menu.addAction(
                f"{preset['name']}  ·  {preset['type']}",
                lambda _=False, p=preset: self._add_preset(p))
        self.preset_button.clicked.connect(
            lambda: self.preset_menu.exec(
                self.preset_button.mapToGlobal(self.preset_button.rect().bottomLeft())))
        head.add_action(self.preset_button)
        col.addWidget(head)

        self.columns = QHBoxLayout()
        self.columns.setSpacing(18)
        col.addLayout(self.columns, 1)

        left = QVBoxLayout()
        left.setSpacing(14)

        pick = Card(18, 10)
        pick.body.addWidget(label("1 · Pick an integration", "h2"))
        self.target = QComboBox()
        self.target.currentIndexChanged.connect(self._target_changed)
        pick.body.addWidget(self.target)
        self.target_note = label("", "caption", True)
        pick.body.addWidget(self.target_note)
        self.refresh_button = IconButton("refresh", "Refresh list", "", 13)
        self.refresh_button.clicked.connect(self.reload_targets)
        pick.body.addWidget(self.refresh_button, 0)
        self.signin_button = IconButton("globe", "Sign in with Google", "primary", 14,
                                        "Sign in once. No token to copy. Works for Google "
                                        "Sheets and for Google's MCP servers.")
        self.signin_button.clicked.connect(self.google_sign_in)
        self.signin_button.hide()
        pick.body.addWidget(self.signin_button, 0)
        left.addWidget(pick)

        plan = Card(18, 10)
        plan.body.addWidget(label("2 · Choose the test and your inputs", "h2"))
        self.action = QComboBox()
        self.action.currentIndexChanged.connect(self._action_changed)
        plan.body.addWidget(self.action)
        self.hint = label("", "caption", True)
        plan.body.addWidget(self.hint)
        self.inputs_host = QWidget()
        self.inputs_form = QFormLayout(self.inputs_host)
        self.inputs_form.setContentsMargins(0, 0, 0, 0)
        self.inputs_form.setVerticalSpacing(8)
        self.inputs: dict[str, QLineEdit] = {}
        plan.body.addWidget(self.inputs_host)
        self.run_button = IconButton("play", "Run test", "primary", 14)
        self.run_button.clicked.connect(self.run_current_test)
        plan.body.addWidget(self.run_button, 0)
        left.addWidget(plan)
        left.addStretch()
        self.columns.addLayout(left, 1)

        results = Card(18, 10)
        top = QHBoxLayout()
        top.addWidget(label("3 · The answer", "h2"))
        top.addStretch()
        self.summary = Badge("Not tested", "neutral")
        top.addWidget(self.summary)
        results.body.addLayout(top)
        self.result_note = label(
            "Each step shows what OfficeMind sent and what the system answered.",
            "caption", True)
        results.body.addWidget(self.result_note)
        self.steps_host = QWidget()
        self.steps_col = QVBoxLayout(self.steps_host)
        self.steps_col.setContentsMargins(0, 0, 0, 0)
        self.steps_col.setSpacing(8)
        results.body.addWidget(self.steps_host)
        results.body.addWidget(label("RAW RESPONSE", "section"))
        self.answer = QPlainTextEdit()
        self.answer.setReadOnly(True)
        self.answer.setMinimumHeight(150)
        self.answer.setPlaceholderText("The system's answer appears here after a test.")
        results.body.addWidget(self.answer, 1)
        results.body.addWidget(label("REST API CONFIGURATION", "section"))
        results.body.addWidget(label(
            "The same call as Python with requests. Copy it into a Code node or another "
            "program. Your key is replaced by a placeholder.", "caption", True))
        self.snippet = QPlainTextEdit()
        self.snippet.setReadOnly(True)
        self.snippet.setMinimumHeight(160)
        self.snippet.setPlaceholderText(
            "Pick an integration to see the request as Python code.")
        results.body.addWidget(self.snippet, 1)
        self.copy_button = IconButton("code", "Copy request code", "", 13)
        self.copy_button.clicked.connect(self.copy_snippet)
        results.body.addWidget(self.copy_button, 0)
        self.columns.addWidget(results, 1)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))

        self.hub.changed.connect(self.reload_targets)
        self.reload_targets()

    # ------------------------------------------------------------ targets
    def reload_targets(self) -> None:
        current = self.target.currentData()
        records = self.hub.custom_items()
        self.target.blockSignals(True)
        self.target.clear()
        for record in records:
            self.target.addItem(f"{record['name']}  ·  {record['type']}", record["id"])
        if not records:
            self.target.addItem("No saved integrations yet", None)
        index = self.target.findData(current)
        if index >= 0:
            self.target.setCurrentIndex(index)
        self.target.blockSignals(False)
        self._target_changed()

    def record(self) -> dict | None:
        return self.hub.store.get(self.target.currentData() or "")

    def _add_preset(self, preset: dict) -> None:
        add_integration_flow(self, self.hub, preset["type"], preset["name"],
                             preset.get("values"))

    def _target_changed(self) -> None:
        record = self.record()
        if record is None:
            self.target_note.setText(
                "Add an integration on the Integrations page, or start from a preset.")
            self.target_note.show()
            self.signin_button.hide()
            self.action.clear()
            self._action_changed()
            self.refresh_snippet()
            return
        self.target_note.setText(record.get("description") or f"{record['type']} integration.")
        self.target_note.show()
        self.signin_button.setVisible(self._can_sign_in(record))
        self.action.blockSignals(True)
        self.action.clear()
        for item in actions_for_test(record["type"]):
            self.action.addItem(item.label, item.key)
        self.action.setCurrentIndex(0)
        self.action.blockSignals(False)
        self._action_changed()

    @staticmethod
    def _can_sign_in(record: dict) -> bool:
        """The sign-in button fits Google Sheets and Google's own MCP servers."""
        if record["type"] == "Google Sheets":
            return True
        config = record.get("config") or {}
        return record["type"] == "MCP server" and str(config.get("auth") or "") == "OAuth"

    def google_sign_in(self) -> None:
        """Sign in to Google and save the tokens on this integration."""
        record = self.record()
        if record is None:
            return
        config = dict(record.get("config") or {})
        scopes = parse_scopes(config.get("scopes"))
        tokens = sign_in_with_google(self, config.get("client_id", ""),
                                     config.get("client_secret", ""),
                                     scopes=scopes or None)
        if not tokens:
            return
        config["token"] = tokens.get("access_token", "")
        if tokens.get("refresh_token"):
            config["refresh_token"] = tokens["refresh_token"]
        try:
            self.hub.update_custom(record["id"], record["name"], record["type"],
                                   record.get("description", ""), config,
                                   record.get("icon", ""))
        except IntegrationError as exc:
            QMessageBox.warning(self, "Sign-in not saved", "\n".join(exc.errors.values()))
            return
        self.reload_targets()
        self.target_note.setText("Signed in to Google. Run a test on this connection now.")

    def _action_changed(self) -> None:
        while self.inputs_form.rowCount():
            self.inputs_form.takeRow(0)
        for edit in self.inputs.values():
            edit.setParent(None)
            edit.deleteLater()
        self.inputs = {}
        record = self.record()
        if record is None:
            self.hint.setText("")
            self.run_button.setEnabled(False)
            return
        self.run_button.setEnabled(True)
        action = next((a for a in actions_for_test(record["type"])
                       if a.key == self.action.currentData()), None)
        if action is None:
            self.hint.setText("")
            return
        self.hint.setText(action.hint)
        for item in action.inputs:
            edit = QPlainTextEdit(item.default) if item.multiline else QLineEdit(item.default)
            edit.setPlaceholderText(item.placeholder)
            if item.multiline:
                edit.setMaximumHeight(120)
            self.inputs_form.addRow(item.label, edit)
            self.inputs[item.key] = edit
        self.refresh_snippet()

    # ----------------------------------------------------------- snippet
    def refresh_snippet(self) -> None:
        """Show the request of the chosen test as Python requests code."""
        record = self.record()
        if record is None:
            self.snippet.setPlainText("")
            return
        self.snippet.setPlainText(request_snippet(
            record["type"], record.get("config") or {},
            self.action.currentData() or default_action(record["type"])))

    def copy_snippet(self) -> None:
        text = self.snippet.toPlainText()
        if not text:
            return
        QApplication.clipboard().setText(text)
        self.copy_button.setText("Copied")

    # -------------------------------------------------------------- run
    def snapshot(self) -> dict:
        record = self.record()
        if record is None:
            return {}
        return {"type_name": record["type"], "config": record.get("config") or {},
                "action_key": self.action.currentData() or default_action(record["type"]),
                "inputs": {key: (edit.toPlainText() if isinstance(edit, QPlainTextEdit)
                                 else edit.text())
                           for key, edit in self.inputs.items()}}

    def execute(self) -> dict:
        """Run the test on this thread. Used by the worker and by tests."""
        plan = self.snapshot()
        if not plan:
            return {"ok": False, "steps": [{
                "name": "Pick an integration", "ok": False,
                "detail": "Add an integration first, then test it here."}], "answer": ""}
        return run_test(**plan, transport=self.transport)

    def run_current_test(self) -> None:
        plan = self.snapshot()
        if not plan:
            return
        self.run_button.set_loading(True)
        self.summary.set_tone("info", "Running…")
        self.show_result({"ok": False, "steps": [], "answer": ""}, running=True)
        self.worker = TestWorker(plan, self.transport, self)
        self.worker.done.connect(self._finished)
        self.worker.start()

    def _finished(self, result: dict) -> None:
        self.run_button.set_loading(False)
        self.show_result(result)

    # ------------------------------------------------------------ render
    def show_result(self, result: dict, running: bool = False) -> None:
        while self.steps_col.count():
            item = self.steps_col.takeAt(0)
            widget = item.widget() if item else None
            if widget is not None:
                widget.deleteLater()
        if running:
            self.steps_col.addWidget(label("Contacting the system…", "muted"))
            self.answer.setPlainText("")
            self.result_note.setText("Each step shows what OfficeMind sent and what the system answered.")
            return
        for step in result.get("steps") or []:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            ok = bool(step.get("ok"))
            line.addWidget(IconLabel("tick" if ok else "x", 16, "ok" if ok else "err"))
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(label(step.get("name", "Step"), "h3"))
            detail = step.get("detail") or ""
            if detail:
                text.addWidget(label(detail, "caption", True))
            line.addLayout(text, 1)
            line.addWidget(Badge("Passed" if ok else "Failed", "ok" if ok else "err"))
            self.steps_col.addWidget(row)
        if not result.get("steps"):
            self.steps_col.addWidget(label("No steps ran.", "muted"))
        ok = bool(result.get("ok"))
        self.summary.set_tone("ok" if ok else "err", "Passed" if ok else "Failed")
        note = "The connection works. You can use it in a workflow."
        if ok and result.get("changes_data"):
            note = "The test sent a real request. Check the records in the other system."
        if not ok:
            note = ("The connection did not pass. Read the failed step, fix the settings "
                    "on the Integrations page, then test again.")
        self.result_note.setText(note)
        raw = result.get("answer") or ""
        if isinstance(raw, (dict, list)):
            raw = json.dumps(raw, indent=2)
        self.answer.setPlainText(str(raw))

    # --------------------------------------------------------- responsive
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_layout()

    def _update_layout(self) -> None:
        from PySide6.QtWidgets import QBoxLayout
        stacked = self.width() < 1000
        self.columns.setDirection(
            QBoxLayout.Direction.TopToBottom if stacked
            else QBoxLayout.Direction.LeftToRight)
