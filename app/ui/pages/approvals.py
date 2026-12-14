"""Approvals page: the real requests of this project, with the shared table behind them.

A decision here is saved in the project, written to the shared approvals table (when
the Database node is set to keep approvals) and emailed back to the mailbox the agents
send from. The workflow then goes on at the next tick.

The **Online database** card is for the hosted project in ``web/`` (Next.js on
Vercel): the admin defines the approval table here, pushes it to the web API, and the
app then only checks the online table and writes the approval rows into it.
"""
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ...services import approval_online, approval_schema, approval_sync
from ...services.approvals import APPROVED, PENDING, REJECTED, ApprovalStore
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, PageHeader, label, scrolled

STATUS_TONE = {PENDING: "warn", APPROVED: "ok", REJECTED: "err", "expired": "neutral"}


class ApprovalCard(Card):
    """One real approval request and its two buttons."""

    def __init__(self, record: dict, page: "ApprovalsPage"):
        super().__init__(18, 12)
        self.record, self.page = record, page
        status = str(record.get("status") or PENDING)
        top = QHBoxLayout()
        top.setSpacing(14)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(label(str(record.get("title") or record.get("id")), "h2"))
        flow = record.get("flow") or record.get("flow_id") or "a workflow"
        col.addWidget(label(f"{record.get('id')} · from {flow}", "caption"))
        top.addLayout(col, 1)
        top.addWidget(Badge(status.title(), STATUS_TONE.get(status, "neutral")),
                      0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        steps = record.get("steps") or []
        waiting = [s for s in steps if s.get("status") == PENDING]
        people = ", ".join(
            str(s.get("employee") or s.get("email") or s.get("agent") or "an approver")
            for s in (waiting or steps))
        info = QHBoxLayout()
        info.setSpacing(10)
        if people:
            info.addWidget(Badge(people[:60], "neutral"))
        if steps:
            info.addWidget(Badge(f"{len(steps)} approver(s)", "info"))
        if record.get("due"):
            info.addWidget(label(f"Due {str(record['due'])[:16].replace('T', ' ')}", "caption", True))
        info.addStretch()
        self.body.addLayout(info)

        if record.get("message"):
            self.body.addWidget(label(str(record["message"]), "muted", True))

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        self.approve = IconButton("tick", "Approve", "success", 14)
        self.reject = IconButton("x", "Reject", "danger", 14)
        self.approve.clicked.connect(lambda: self.page.decide(record, True))
        self.reject.clicked.connect(lambda: self.page.decide(record, False))
        self.actions.addWidget(self.approve)
        self.actions.addWidget(self.reject)
        self.actions.addStretch()
        if status != PENDING:
            self.approve.setVisible(False)
            self.reject.setVisible(False)
        self.body.addLayout(self.actions)


class ApprovalsPage(QWidget):
    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(16)
        self.head = PageHeader("Approvals", "")
        col.addWidget(self.head)
        row = QHBoxLayout()
        self.chips = Chips(["Pending", "Approved", "Rejected"], "Pending")
        self.chips.changed.connect(lambda _: self._apply())
        row.addWidget(self.chips)
        row.addStretch()
        refresh = IconButton("bolt", "Refresh", "outline", 13)
        refresh.clicked.connect(self.reload)
        row.addWidget(refresh)
        col.addLayout(row)

        # The online database: the Next.js project in web/, on Vercel.
        self.online_card = Card(14, 8)
        self.online_card.body.addWidget(label("Online database", "fieldLabel"))
        self.online_note = label("", "caption", True)
        self.online_card.body.addWidget(self.online_note)

        schema = approval_schema.load(workspace)
        self.table_name = QLineEdit(str(schema.get("name") or ""))
        self.table_name.setPlaceholderText("Table name, for example officemind_approvals")
        self.table_columns = QLineEdit(approval_schema.columns_text(schema))
        self.table_columns.setPlaceholderText("Columns, for example id:text, title:text")
        name_line = QHBoxLayout()
        name_line.setSpacing(8)
        name_line.addWidget(label("Table", "caption", True))
        name_line.addWidget(self.table_name, 1)
        self.online_card.body.addLayout(name_line)
        column_line = QHBoxLayout()
        column_line.setSpacing(8)
        column_line.addWidget(label("Columns", "caption", True))
        column_line.addWidget(self.table_columns, 1)
        self.online_card.body.addLayout(column_line)
        self.online_card.body.addWidget(label(
            "Types: text, number, integer, boolean, date, json. The admin pushes the table "
            "once; after that the app only checks it.", "caption", True))

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.push_button = IconButton("upload", "Push table", "outline", 13,
                                      "Make the table in the online database")
        self.push_button.clicked.connect(lambda: self._run("push"))
        self.check_button = IconButton("tick", "Check online", "outline", 13,
                                       "Look at the online table")
        self.check_button.clicked.connect(lambda: self._run("check"))
        self.sync_button = IconButton("refresh", "Sync online", "", 13,
                                      "Send waiting approvals and read the online answers")
        self.sync_button.clicked.connect(lambda: self._run("sync"))
        actions.addWidget(self.push_button)
        actions.addWidget(self.check_button)
        actions.addWidget(self.sync_button)
        actions.addStretch()
        self.online_card.body.addLayout(actions)
        col.addWidget(self.online_card)

        self._worker: SchemaWorker | None = None
        self.table_note = label("", "caption", True)
        col.addWidget(self.table_note)
        self.note = label("", "caption", True)
        col.addWidget(self.note)
        self.list_host = QWidget()
        self.cards_layout = QVBoxLayout(self.list_host)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(14)
        col.addWidget(self.list_host)
        self.empty = label("No approvals yet. A workflow with a \"Wait for approval\" "
                           "step asks here.", "muted", True)
        col.addWidget(self.empty)
        col.addStretch()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))
        self.cards: list[ApprovalCard] = []
        self.state = "Pending"
        self.reload()

    # -- data -------------------------------------------------------------
    def _store(self) -> ApprovalStore:
        return ApprovalStore(self.workspace)

    def _base(self) -> str:
        """The address of the online project, saved on the Database step."""
        return approval_online.base_url(self.workspace)

    def _schema(self) -> dict:
        """The definition in the card, saved to the project."""
        definition = approval_schema.save(self.workspace, {
            "name": self.table_name.text().strip(),
            "columns": approval_schema.parse_columns(self.table_columns.text())})
        self.table_name.setText(definition["name"])
        self.table_columns.setText(approval_schema.columns_text(definition))
        return definition

    def _refresh_online_note(self) -> None:
        base = self._base()
        self.online_note.setText(
            f"Address: {base}. The web project in 'web/' serves it. The admin pushes "
            "the table; the app only checks it." if base else
            "No online address yet. Put the Vercel address on the Database step of the "
            "workflow, and its API key with it.")
        ready = bool(base) and not self._worker
        for button in (self.push_button, self.check_button, self.sync_button):
            button.setEnabled(ready)

    def _run(self, action: str) -> None:
        """Push the table, check it, or sync; all away from the window."""
        if self.workspace is None or (self._worker and self._worker.isRunning()):
            return
        base = self._base()
        if not base:
            self.note.setText("Put the Vercel address on the Database step first.")
            self.note.setVisible(True)
            return
        try:
            schema = self._schema()
        except ValueError as exc:
            self.note.setText(str(exc))
            self.note.setVisible(True)
            return
        self.note.setText({"push": "Pushing the table to the online database…",
                           "check": "Checking the online table…",
                           "sync": "Talking to the online database…"}[action])
        self.note.setVisible(True)
        self._worker = SchemaWorker(self.workspace, base, action, schema, self)
        self._worker.done.connect(self._done)
        self._worker.start()
        self._refresh_online_note()

    def _done(self, report: dict) -> None:
        self._worker = None
        self._refresh_online_note()
        if report.get("error"):
            self.note.setText(f"The online database: {report['error']}")
        elif report.get("action") == "push":
            self.note.setText(
                f"The online table '{report.get('name')}' "
                + ("was made." if report.get("created") else "was already there.")
                + (f" Missing: {', '.join(report['missing'])}." if report.get("missing") else ""))
        elif report.get("action") == "check":
            self.note.setText(
                f"The online table '{report.get('name')}' is there, with "
                f"{len(report.get('columns') or [])} column(s)." if report.get("exists")
                else f"The online table '{report.get('name')}' is not there. Push the table.")
        else:
            self.note.setText(
                f"Sent {report.get('pushed', 0)} approval(s); read {report.get('pulled', 0)} "
                f"online row(s) and {report.get('votes', 0)} new answer(s). "
                f"The local log keeps {report.get('logged', 0)} approval(s)."
                + (" " + " ".join(report.get("warnings") or [])
                   if report.get("warnings") else ""))
        self.note.setVisible(True)
        self.reload()

    def reload(self) -> None:
        self._refresh_online_note()
        for card in self.cards:
            card.setParent(None)
            card.deleteLater()
        self.cards = []
        if self.workspace is None:
            self.table_note.setText("Open a project to see its approvals.")
            self.empty.show()
            self._apply()
            return
        try:
            store = self._store()
            records = sorted(store.store.list(), key=lambda r: str(r.get("created") or ""),
                             reverse=True)
            table = store.table
        except Exception as exc:                # noqa: BLE001 - shown as a note
            self.note.setText(f"The approvals could not be read: {exc}")
            self.empty.show()
            self._apply()
            return
        self.table_note.setText(
            "Approvals table: " + (table.describe() if table is not None else "not set")
            + ". Change it on the Database node of the workflow.")
        self.note.setText(store.table_error)
        self.note.setVisible(bool(store.table_error))
        for record in records:
            card = ApprovalCard(record, self)
            self.cards_layout.addWidget(card)
            self.cards.append(card)
        self.empty.setVisible(not records)
        self._apply()

    def _apply(self) -> None:
        self.state = self.chips.current()
        for card in self.cards:
            card.setVisible(str(card.record.get("status") or "").title() == self.state)
        pending = sum(1 for c in self.cards if c.record.get("status") == PENDING)
        self.head.sub_label.setText(
            f"{pending} waiting for you · decisions are saved to the approvals table "
            "and emailed back to the agent mailbox")
        self.head.sub_label.setVisible(True)

    # -- decision ---------------------------------------------------------
    def decide(self, record: dict, approved: bool) -> None:
        """Save the decision, write it to the table and email it back."""
        self.note.setText("Saving the decision…")
        self.worker = DecisionWorker(self.workspace, record, approved, self)
        self.worker.done.connect(self._decided)
        self.worker.start()

    def _decided(self, result: dict) -> None:
        self.note.setText(" ".join(result.get("lines") or []))
        self.note.setVisible(True)
        self.reload()


class SchemaWorker(QThread):
    """Pushes, checks or syncs the online table, away from the window."""

    done = Signal(dict)

    def __init__(self, workspace, base: str, action: str, schema: dict, parent=None):
        super().__init__(parent)
        self.workspace, self.base = workspace, base
        self.action, self.schema = action, schema

    def run(self) -> None:
        try:
            if self.action == "push":
                answer = approval_schema.define(self.workspace, self.base, self.schema)
            elif self.action == "check":
                answer = approval_schema.check(self.workspace, self.base, self.schema)
            else:
                answer = approval_sync.sync(self.workspace, self.base)
            answer["action"] = self.action
            answer.setdefault("name", self.schema.get("name"))
            self.done.emit(answer)
        except Exception as exc:                # noqa: BLE001 - shown on the page
            self.done.emit({"error": str(exc), "action": self.action,
                            "name": self.schema.get("name")})


class DecisionWorker(QThread):
    """Applies one decision away from the window: project, table, then email."""

    done = Signal(dict)

    def __init__(self, workspace, record: dict, approved: bool, parent=None):
        super().__init__(parent)
        self.workspace, self.record, self.approved = workspace, record, approved

    def run(self) -> None:
        from ...agents import channels
        from ...services.approvals import send_decision_email

        lines = []
        try:
            store = ApprovalStore(self.workspace)
            saved = store.decide(self.record["id"], "", self.approved,
                                 comment="Decided in the Approvals page", any_pending=True)
            lines.append(f"Approval {saved['id']} is {saved['status']}.")
            if store.table is not None and store.table.enabled:
                lines.append("Saved to the approvals table." if not store.table_error
                             else f"The approvals table did not take it: {store.table_error}")
        except (KeyError, ValueError) as exc:
            self.done.emit({"ok": False, "lines": [str(exc)]})
            return
        except Exception as exc:                # noqa: BLE001 - shown on the page
            self.done.emit({"ok": False, "lines": [f"The decision failed: {exc}"]})
            return
        try:
            mail = channels.load_from_workspace(self.workspace)
            lines.append(send_decision_email(mail, saved))
        except Exception as exc:                # noqa: BLE001
            lines.append(f"The decision email did not go out: {exc}")
        self.done.emit({"ok": True, "lines": lines})
