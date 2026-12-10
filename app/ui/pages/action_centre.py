"""Action Centre: every proposed operation, its authorization and its evidence.

Nothing here decides anything. The centre shows the exact operation OfficeMind
prepared, the target system, the payload and its hash, the authorization record the
native system returned, the execution result and the verification evidence. Buttons
call the action engine, which enforces every policy check again.
"""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QFrame, QHBoxLayout, QHeaderView, QLineEdit,
    QMessageBox, QPlainTextEdit, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ...ops.actions import ProposalError, describe
from ..ops_hub import OpsHub
from ..responsive import PageMargins
from ..widgets import Badge, Card, IconButton, label

TONES = {
    "prepared": ("Prepared", "info"), "awaiting_authorization": ("Awaiting authorization", "warn"),
    "authorized": ("Authorized", "info"), "executed": ("Executed", "ok"),
    "failed": ("Failed", "err"), "rejected": ("Rejected", "err"), "expired": ("Expired", "neutral"),
}


def _mono(widget: QPlainTextEdit) -> None:
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    widget.setFont(font)


class ActionCentrePage(QWidget):
    def __init__(self, hub: OpsHub | None = None):
        super().__init__()
        from ..ops_hub import get_ops_hub
        self.hub = hub or get_ops_hub()
        self.selected_id = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(30, 26, 30, 24)
        PageMargins(self, root)
        root.setSpacing(14)

        top = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(label("Action Centre", "title"))
        heading.addWidget(label(
            "Proposed operations, the native system's authorization, results and evidence.",
            "subtitle", True))
        top.addLayout(heading, 1)
        self.mode_badge = Badge("Simulation", "warn")
        top.addWidget(self.mode_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.refresh_button = IconButton("refresh", "Refresh", "outline", 13)
        self.refresh_button.clicked.connect(self.refresh)
        self.expire_button = IconButton("clock", "Expire stale", "", 13,
                                        "Close proposals past their time")
        self.expire_button.clicked.connect(self.expire_stale)
        self.retry_button = IconButton("bolt", "Retry queued", "", 13,
                                       "Run operations that a failed system left waiting")
        self.retry_button.clicked.connect(self.retry_offline)
        actions.addWidget(self.refresh_button)
        actions.addWidget(self.expire_button)
        actions.addWidget(self.retry_button)
        actions.addStretch()
        self.counts = label("", "caption")
        actions.addWidget(self.counts)
        root.addLayout(actions)

        self.mode_note = label("", "caption", True)
        root.addWidget(self.mode_note)

        row = QHBoxLayout()
        self.row_layout = row
        row.setSpacing(14)
        table_card = Card(0, 0)
        self.table = self._build_table()
        table_card.body.addWidget(self.table)
        row.addWidget(table_card, 1)

        self.detail = Card(16, 10)
        self.detail.setMinimumWidth(280)
        self._build_detail()
        row.addWidget(self.detail)
        root.addLayout(row, 1)

        self.table.currentCellChanged.connect(lambda r, *_: self._show_row(r))
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.content_scroll = scroll
        self.hub.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------- table
    def _build_table(self) -> QTableWidget:
        heads = ["Status", "System", "Operation", "Record", "When"]
        table = QTableWidget(0, len(heads))
        table.setHorizontalHeaderLabels(heads)
        table.setMinimumWidth(360)
        table.verticalHeader().setVisible(False)
        table.setShowGrid(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        header = table.horizontalHeader()
        header.setMinimumSectionSize(64)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 185), (1, 140), (2, 100), (4, 132)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            table.setColumnWidth(column, width)
        header.setHighlightSections(False)
        return table

    def _build_detail(self) -> None:
        self.d_title = label("No operation selected", "h2", True)
        self.d_meta = label("", "caption", True)
        self.d_badge = Badge("", "neutral")
        self.d_badge.hide()
        top = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(self.d_title)
        column.addWidget(self.d_meta)
        top.addLayout(column, 1)
        top.addWidget(self.d_badge, 0, Qt.AlignmentFlag.AlignTop)
        self.detail.body.addLayout(top)

        self.detail.body.addWidget(label("EXACT PAYLOAD", "section"))
        self.payload_view = QPlainTextEdit()
        self.payload_view.setReadOnly(True)
        self.payload_view.setMaximumHeight(130)
        self.payload_view.setPlaceholderText("No payload")
        _mono(self.payload_view)
        self.detail.body.addWidget(self.payload_view)
        self.hash_label = label("", "caption", True)
        self.hash_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.body.addWidget(self.hash_label)

        self.detail.body.addWidget(label("NATIVE AUTHORIZATION", "section"))
        self.auth_label = label("", "muted", True)
        self.detail.body.addWidget(self.auth_label)
        self._open_url = ""
        self.open_button = IconButton("globe", "Open approval page", "outline", 13)
        self.open_button.clicked.connect(self.open_interaction)
        self.open_button.hide()
        self.simulate_button = IconButton("bolt", "Simulate approval", "", 13,
                                          "Test only: ask the simulated system to approve")
        self.simulate_button.clicked.connect(self.simulate_native_approval)
        self.simulate_button.hide()
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Native system's authorization reference")
        self.reference.returnPressed.connect(self.record_authorization)
        self.record_button = IconButton("check", "Record authorization", "primary", 13)
        self.record_button.clicked.connect(self.record_authorization)
        self.detail.body.addWidget(self.reference)
        self.detail.body.addWidget(self.record_button)
        button_row = QHBoxLayout()
        button_row.setSpacing(6)
        button_row.addWidget(self.open_button)
        button_row.addWidget(self.simulate_button)
        button_row.addStretch()
        self.detail.body.addLayout(button_row)
        self.auth_error = label("", "caption", True)
        self.auth_error.hide()
        self.detail.body.addWidget(self.auth_error)

        self.run_button = IconButton("play", "Run this read", "", 13)
        self.run_button.clicked.connect(self.run_read)
        self.run_button.hide()
        self.detail.body.addWidget(self.run_button)

        self.detail.body.addWidget(label("RESULT AND VERIFICATION", "section"))
        self.result_label = label("Nothing has run yet.", "muted", True)
        self.detail.body.addWidget(self.result_label)
        self.evidence_view = QPlainTextEdit()
        self.evidence_view.setReadOnly(True)
        self.evidence_view.setMaximumHeight(150)
        _mono(self.evidence_view)
        self.evidence_view.hide()
        self.detail.body.addWidget(self.evidence_view)

        self.detail.body.addWidget(label("AUDIT EVIDENCE", "section"))
        self.audit_label = label("", "caption", True)
        self.detail.body.addWidget(self.audit_label)
        self.detail.body.addStretch()

    # -------------------------------------------------------------- data
    def refresh(self) -> None:
        stack = self.hub.stack
        self.mode_badge.set_tone("warn" if stack.simulated else "ok",
                                 "Simulation" if stack.simulated else "Live")
        self.mode_note.setText(
            "Simulation mode: no live system is contacted. Approvals here are test data."
            if stack.simulated else
            "Live mode: each write needs the integrated system's own authorization.")
        proposals = stack.engine.proposals(200)
        self._rows = proposals
        self.table.blockSignals(True)
        self.table.setRowCount(len(proposals))
        for row, proposal in enumerate(proposals):
            self.table.setRowHeight(row, 48)
            for column in range(5):
                self.table.setItem(row, column, QTableWidgetItem(""))
            text, tone = TONES.get(proposal.get("status", ""), (proposal.get("status", ""), "neutral"))
            status = label(text)
            status.setProperty("executionStatus", tone)
            self.table.setIndexWidget(self.table.model().index(row, 0), self._cell(status))
            system = label(proposal.get("target_system", ""), "h3")
            system.setToolTip(str(proposal.get("requested_by", "")))
            self.table.setIndexWidget(self.table.model().index(row, 1), self._cell(system))
            self.table.setIndexWidget(self.table.model().index(row, 2),
                                      self._cell(label(proposal.get("operation", ""), "muted")))
            self.table.setIndexWidget(self.table.model().index(row, 3),
                                      self._cell(label(proposal.get("record", "—"), "muted")))
            self.table.setIndexWidget(self.table.model().index(row, 4),
                                      self._cell(label(str(proposal.get("created", ""))[:16]
                                                       .replace("T", " "), "caption")))
        self.table.blockSignals(False)
        pending = len([p for p in proposals if p.get("status") == "awaiting_authorization"])
        queued = len(stack.outbox.pending())
        self.counts.setText(f"{len(proposals)} operation(s) · {pending} awaiting authorization · "
                            f"{queued} queued")
        self.retry_button.setText(f"Retry queued ({queued})")
        self.retry_button.setEnabled(queued > 0)
        wanted = self.selected_id
        index = next((i for i, p in enumerate(proposals) if p["id"] == wanted), None)
        if index is None and proposals:
            index = 0
        if index is None:
            self.table.clearSelection()
            self._clear_detail()
        else:
            self.table.selectRow(index)
            self._show_row(index)

    @staticmethod
    def _cell(widget: QWidget) -> QWidget:
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.addWidget(widget, 1)
        return host

    def select(self, proposal_id: str) -> None:
        self.selected_id = proposal_id
        self.refresh()

    def _proposal(self) -> dict | None:
        return next((p for p in getattr(self, "_rows", []) if p["id"] == self.selected_id), None)

    # ------------------------------------------------------------ detail
    def _show_row(self, row: int) -> None:
        if row < 0 or row >= len(getattr(self, "_rows", [])):
            self._clear_detail()
            return
        proposal = self._rows[row]
        self.selected_id = proposal["id"]
        status = proposal.get("status", "")
        text, tone = TONES.get(status, (status, "neutral"))
        self.d_title.setText(describe(proposal))
        self.d_meta.setText(
            f"{proposal.get('connector_kind', '')} · {proposal.get('access', '')} · "
            f"requested by {proposal.get('requested_by', '')} · {proposal.get('created', '')[:16]}")
        self.d_badge.set_tone(tone, text)
        self.d_badge.show()
        self.payload_view.setPlainText(json.dumps(proposal.get("payload") or {},
                                                  indent=2, sort_keys=True))
        self.hash_label.setText(f"Payload hash: {proposal.get('payload_hash', '')}")

        authorization = proposal.get("authorization") or {}
        interaction = proposal.get("interaction") or {}
        self._open_url = str(interaction.get("url") or "")
        if authorization.get("reference"):
            self.auth_label.setText(
                f"Authorized by {proposal.get('target_system', '')} · "
                f"{authorization.get('decided_by', '')} · "
                f"reference {authorization.get('reference', '')}")
        elif status == "awaiting_authorization":
            self.auth_label.setText(
                f"Waiting for {proposal.get('target_system', '')} to authorize this exact "
                f"payload. The employee signs in there; OfficeMind does not approve it. "
                f"Request {proposal.get('native_request_id', '')}.")
        else:
            self.auth_label.setText("No native authorization has been recorded.")
        awaiting = status == "awaiting_authorization"
        self.reference.setVisible(awaiting)
        self.record_button.setVisible(awaiting)
        self.open_button.setVisible(bool(self._open_url) and awaiting)
        self.simulate_button.setVisible(awaiting and self.hub.stack.simulated)
        self.run_button.setVisible(status == "prepared" and proposal.get("access") == "read")
        self.auth_error.hide()

        result = proposal.get("result_summary") or {}
        verification = proposal.get("verification") or {}
        if result or verification or proposal.get("error"):
            lines = []
            if result:
                lines.append(f"Answer status: {result.get('status', '—')}")
            if verification:
                lines.append("Verification: " + ("passed" if verification.get("verified")
                                                 else "failed"))
            if proposal.get("error"):
                lines.append(f"Error: {proposal['error']}")
            self.result_label.setText("\n".join(lines))
        else:
            self.result_label.setText("Nothing has run yet.")
        evidence = {}
        if verification:
            evidence["verification"] = verification
        if result:
            evidence["result"] = result
        self.evidence_view.setVisible(bool(evidence))
        self.evidence_view.setPlainText(json.dumps(evidence, indent=2, sort_keys=True)
                                        if evidence else "")

        audit = [row for row in self.hub.stack.audit.list(200)
                 if row.get("subject") == proposal["id"]]
        self.audit_label.setText("\n".join(
            f"{row.get('at', '')[:19]} · {row.get('action', '')} · {row.get('detail', '')}"[:240]
            for row in reversed(audit)) or "No audit rows yet.")

    def _clear_detail(self) -> None:
        self.d_title.setText("No operation selected")
        self.d_meta.setText("")
        self.d_badge.hide()
        self.payload_view.setPlainText("")
        self.hash_label.setText("")
        self.auth_label.setText("")
        self.reference.hide()
        self.record_button.hide()
        self.open_button.hide()
        self.simulate_button.hide()
        self.run_button.hide()
        self.result_label.setText("Nothing has run yet.")
        self.evidence_view.hide()
        self.audit_label.setText("")

    # ---------------------------------------------------------- actions
    def open_interaction(self) -> None:
        if not self._open_url:
            return
        if self._open_url.startswith(("https://", "http://")):
            QDesktopServices.openUrl(QUrl(self._open_url))
            return
        QMessageBox.information(
            self, "Simulated approval",
            "This is a simulated sign-in step, so there is no external page. In live mode "
            "this opens the integrated system's own sign-in or approval screen.\n\n"
            "Use \"Simulated approval (test)\" to complete the test flow.")

    def simulate_native_approval(self) -> None:
        proposal = self._proposal()
        if proposal is None:
            return
        try:
            reference = self.hub.service.simulate_approval(proposal)
        except Exception as exc:                        # noqa: BLE001 - shown inline
            self._show_auth_error(str(exc))
            return
        self.reference.setText(reference)
        self._record(reference)

    def record_authorization(self) -> None:
        reference = self.reference.text().strip()
        if not reference:
            self._show_auth_error("Enter the reference the integrated system returned.")
            return
        self._record(reference)

    def _record(self, reference: str) -> None:
        proposal = self._proposal()
        if proposal is None:
            return
        try:
            self.hub.stack.runtime.finish(proposal["id"], reference,
                                          employee_id=self.hub.service.employee_id())
        except Exception as exc:                        # noqa: BLE001 - shown inline
            self._show_auth_error(str(exc))
            self.refresh()
            return
        self.hub.notify()

    def run_read(self) -> None:
        proposal = self._proposal()
        if proposal is None:
            return
        try:
            self.hub.stack.engine.execute(proposal["id"])
        except ProposalError as exc:
            self._show_auth_error(str(exc))
        self.hub.notify()

    def expire_stale(self) -> None:
        changed = self.hub.stack.engine.expire_stale()
        self.hub.notify()
        QMessageBox.information(self, "Expired proposals",
                                f"{changed} proposal(s) closed without running.")

    def retry_offline(self) -> None:
        try:
            result = self.hub.stack.engine.retry_offline()
        except Exception as exc:                        # noqa: BLE001 - shown to the person
            QMessageBox.warning(self, "Retry stopped", str(exc))
            result = {"done": [], "failed": []}
        self.hub.notify()
        QMessageBox.information(
            self, "Retry queued",
            f"Finished {len(result['done'])}. Still waiting: {len(result['failed'])}.\n"
            f"Back at the native authorization step: {len(result.get('waiting', []))}.\n"
            "A queued write needs a new authorization from its system, so it returns "
            "to Awaiting authorization instead of running twice.")

    def _show_auth_error(self, message: str) -> None:
        self.auth_error.setText(message)
        self.auth_error.show()

    # --------------------------------------------------------- layout
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_responsive_layout()
        self.refresh()

    def _update_responsive_layout(self) -> None:
        compact = self.width() < 980
        self.row_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self.detail.setMinimumWidth(0 if compact else 300)
        self.detail.setMaximumWidth(16777215 if compact else 420)
