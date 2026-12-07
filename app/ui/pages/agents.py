"""AI Agents: staff directory, one agent per employee, per-agent workflows, live requests."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget,
)

from ...agents import channels
from ...agents.engine import Engine
from ...agents.intents import request_code
from ...agents.runtime import AgentRuntime
from ...agents.store import OrgStore, ValidationError
from ...agents.workflows import TEMPLATES, template_for
from ..responsive import PageMargins
from ..widgets import Badge, Card, IconButton, PageHeader, Toggle, label, scrolled
from .agents_dialogs import ChannelsDialog, EmployeeDialog, WorkflowDialog

STATUS_TONE = {"approved": "ok", "pending": "warn", "collecting": "info",
               "rejected": "err", "cancelled": "neutral", "stalled": "err"}


def default_store_path() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / "agents" / "agents.db"


def _clear(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear(item.layout())


def _contact(emp: dict) -> str:
    return "  |  ".join(v for v in (emp.get("email"), emp.get("phone") and "+" + emp["phone"]) if v)


class AgentsPage(QWidget):
    def __init__(self, settings: QSettings | None = None, store: OrgStore | None = None):
        super().__init__()
        self.settings = settings  # kept for backwards compatibility; data now lives in the store
        self.store = store or OrgStore(default_store_path())
        self.engine = Engine(self.store)
        self.runtime: AgentRuntime | None = None

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(16)
        col.addWidget(PageHeader(
            "AI Agents",
            "Create an agent for each position. Each agent is linked to its employee's email and phone, "
            "follows its own workflows and routes work through your organisation structure."))

        # ---- service
        service = Card(18, 12)
        row = QHBoxLayout()
        row.addWidget(label("Agent service", "h2"))
        self.service_badge = Badge("Stopped", "neutral")
        row.addWidget(self.service_badge)
        row.addStretch()
        channels_btn = IconButton("settings", "Channels", "outline", 14)
        channels_btn.clicked.connect(self._open_channels)
        self.service_btn = IconButton("play", "Start service", "primary", 14)
        self.service_btn.clicked.connect(self._toggle_service)
        row.addWidget(channels_btn)
        row.addWidget(self.service_btn)
        service.body.addLayout(row)
        self.service_note = label("", "caption", True)
        service.body.addWidget(self.service_note)
        col.addWidget(service)

        # ---- staff
        self.staff_card = Card(18, 12)
        head = QHBoxLayout()
        head.addWidget(label("Staff directory", "h2"))
        head.addStretch()
        add = IconButton("plus", "Add employee", "primary", 14)
        add.clicked.connect(lambda: self._edit_employee(None))
        head.addWidget(add)
        self.staff_card.body.addLayout(head)
        self.staff_list = QVBoxLayout()
        self.staff_list.setSpacing(8)
        self.staff_card.body.addLayout(self.staff_list)
        col.addWidget(self.staff_card)

        # ---- create agent
        create = Card(18, 12)
        create.body.addWidget(label("Create an agent", "h2"))
        create.body.addWidget(label(
            "Pick the employee and a starting role. The role sets the first workflows, which you can "
            "switch on or off and edit per agent.", "caption", True))
        fields = QHBoxLayout()
        self.agent_employee = QComboBox()
        self.agent_role = QComboBox()
        self.agent_role.setEditable(True)
        self.agent_role.addItems([*TEMPLATES, "Custom"])
        self.agent_role.setCurrentText("Secretary")
        fields.addWidget(self.agent_employee, 1)
        fields.addWidget(self.agent_role, 1)
        self._stackable = [fields]
        create.body.addLayout(fields)
        create_btn = IconButton("plus", "Create agent", "primary", 14)
        create_btn.clicked.connect(self._create_agent)
        create.body.addWidget(create_btn, 0, Qt.AlignmentFlag.AlignRight)
        col.addWidget(create)

        # ---- agents
        self.agent_card = Card(18, 12)
        self.agent_card.body.addWidget(label("Your agents", "h2"))
        self.agent_list = QVBoxLayout()
        self.agent_list.setSpacing(10)
        self.agent_card.body.addLayout(self.agent_list)
        col.addWidget(self.agent_card)

        # ---- requests + activity
        self.request_card = Card(18, 12)
        self.request_card.body.addWidget(label("Requests in progress", "h2"))
        self.request_list = QVBoxLayout()
        self.request_list.setSpacing(8)
        self.request_card.body.addLayout(self.request_list)
        self.request_card.body.addWidget(label("Recent activity", "h2"))
        self.activity = label("", "caption", True)
        self.request_card.body.addWidget(self.activity)
        col.addWidget(self.request_card)
        col.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))

        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self._refresh_live)
        self._refresh_all()

    # ------------------------------------------------------------ lifecycle / layout
    def showEvent(self, event):
        super().showEvent(event)
        self._update_responsive_layout()
        self._refresh_all()
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        direction = (QBoxLayout.Direction.TopToBottom if self.width() < 760
                     else QBoxLayout.Direction.LeftToRight)
        for row in self._stackable:
            row.setDirection(direction)

    def _refresh_all(self):
        self._render_staff()
        self._render_agent_picker()
        self._render_agents()
        self._refresh_live()

    def _refresh_live(self):
        self._render_requests()
        self._render_service()
        self.activity.setText("\n".join(
            f"{a['ts'].replace('T', ' ')}  {a['actor']}: {a['action'].replace('_', ' ')}"
            + (f" - {a['detail']}" if a["detail"] else "") for a in self.store.list_audit(8)) or "Nothing yet.")

    # ------------------------------------------------------------ service
    def _render_service(self):
        running = bool(self.runtime and self.runtime.status["running"])
        self.service_badge.set_tone("ok" if running else "neutral", "Running" if running else "Stopped")
        self.service_btn.setText("Stop service" if running else "Start service")
        cfg = channels.ChannelConfig.load(self.store)
        parts = [f"Email in: {'on' if cfg.can_receive_email else 'not set'}",
                 f"Email out: {'on' if cfg.can_send_email else 'not set'}",
                 f"WhatsApp: {'on' if cfg.can_use_whatsapp else 'not set'}"]
        if running:
            st = self.runtime.status
            parts.append(f"sent {st['sent']}, failed {st['failed']}")
            if st["last_error"]:
                parts.append(f"last error: {st['last_error']}")
        self.service_note.setText("  |  ".join(parts) + ". The service must be running for agents to "
                                  "answer messages and for queued messages to be delivered.")

    def _toggle_service(self):
        if self.runtime and self.runtime.status["running"]:
            self.runtime.stop()
        else:
            try:
                self.runtime = AgentRuntime(self.store, channels.ChannelConfig.load(self.store), self.engine)
                self.runtime.start()
            except OSError as exc:
                QMessageBox.warning(self, "Couldn't start the service", str(exc))
                self.runtime = None
        self._render_service()

    def _open_channels(self):
        ChannelsDialog(self.store, self).exec()
        self._render_service()

    # ------------------------------------------------------------ staff
    def _render_staff(self):
        _clear(self.staff_list)
        people = self.store.list_employees()
        if not people:
            self.staff_list.addWidget(label(
                "No employees yet. Add the people in your organisation first, then give each position "
                "an agent.", "caption", True))
            return
        names = {p["id"]: p["name"] for p in people}
        for person in people:
            row = QHBoxLayout()
            info = QVBoxLayout()
            info.setSpacing(2)
            info.addWidget(label(f"{person['name']} - {person['position']}", "h3"))
            reports = f"Reports to {names[person['manager_id']]}" if person["manager_id"] in names else "Top of organisation"
            info.addWidget(label(f"{_contact(person)}  |  {reports}", "caption", True))
            row.addLayout(info, 1)
            if self.store.agent_for(person["id"]):
                row.addWidget(Badge("Has agent", "accent"))
            edit = IconButton("pen", "", "icon", 16, "Edit employee")
            edit.clicked.connect(lambda _=False, p=person: self._edit_employee(p))
            drop = IconButton("x", "", "icon", 16, "Remove employee")
            drop.clicked.connect(lambda _=False, p=person: self._remove_employee(p))
            row.addWidget(edit)
            row.addWidget(drop)
            holder = QWidget()
            holder.setLayout(row)
            self.staff_list.addWidget(holder)

    def _edit_employee(self, person):
        if EmployeeDialog(self.store, person, self).exec():
            self._refresh_all()

    def _remove_employee(self, person):
        answer = QMessageBox.question(
            self, "Remove employee",
            f"Remove {person['name']}? Their agent is deleted and their reports move up to their manager.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.remove_employee(person["id"])
        except ValidationError as exc:
            QMessageBox.warning(self, "Can't remove", str(exc))
        self._refresh_all()

    # ------------------------------------------------------------ agents
    def _render_agent_picker(self):
        self.agent_employee.clear()
        for person in self.store.list_employees():
            if not self.store.agent_for(person["id"]):
                self.agent_employee.addItem(f"{person['name']} - {person['position']}", person["id"])
        if self.agent_employee.count() == 0:
            self.agent_employee.addItem("(every employee already has an agent)", "")

    def _create_agent(self):
        emp_id, role = self.agent_employee.currentData(), self.agent_role.currentText().strip()
        try:
            self.store.create_agent(emp_id or "", role, template_for(role))
        except ValidationError as exc:
            QMessageBox.warning(self, "Can't create agent", str(exc))
            return
        self._refresh_all()

    def _render_agents(self):
        _clear(self.agent_list)
        agents = self.store.list_agents()
        if not agents:
            self.agent_list.addWidget(label(
                "No agents yet. Choose an employee above, for example your secretary, and create "
                "their agent.", "caption", True))
            return
        for agent in agents:
            emp = self.store.get_employee(agent["employee_id"]) or {}
            card = Card(14, 8)
            top = QHBoxLayout()
            details = QVBoxLayout()
            details.setSpacing(3)
            details.addWidget(label(f"{agent['name']} for {emp.get('name', '?')}", "h2"))
            details.addWidget(label(f"Linked to {_contact(emp)}  |  messages go out by {emp.get('channel', '?')}",
                                    "caption", True))
            top.addLayout(details, 1)
            top.addWidget(Badge(agent["role"], "accent"), 0, Qt.AlignmentFlag.AlignTop)
            enabled = Toggle(agent["enabled"])
            enabled.toggled.connect(lambda on, key=agent["id"]: self.store.set_agent_enabled(key, on))
            top.addWidget(enabled, 0, Qt.AlignmentFlag.AlignTop)
            remove = IconButton("x", "", "icon", 16, "Delete agent")
            remove.clicked.connect(lambda _=False, key=agent["id"]: self._delete_agent(key))
            top.addWidget(remove, 0, Qt.AlignmentFlag.AlignTop)
            card.body.addLayout(top)
            for wf in agent["workflows"]:
                line = QHBoxLayout()
                switch = Toggle(wf["enabled"])
                switch.toggled.connect(lambda on, a=agent["id"], w=wf["id"]: self._toggle_workflow(a, w, on))
                line.addWidget(switch)
                line.addWidget(label(f"{wf['name']}  -  {self._describe(wf)}", "muted", True), 1)
                card.body.addLayout(line)
            edit = IconButton("code", "Edit workflows", "outline", 14)
            edit.clicked.connect(lambda _=False, a=agent: self._edit_workflows(a))
            card.body.addWidget(edit, 0, Qt.AlignmentFlag.AlignLeft)
            self.agent_list.addWidget(card)

    @staticmethod
    def _describe(wf: dict) -> str:
        approvers = [s["approver"] for s in wf["steps"] if s["type"] == "approve"]
        if approvers:
            return "approval: " + " > ".join(approvers)
        return "no approval" + (" (keywords: " + ", ".join(wf["keywords"]) + ")" if wf["keywords"] else "")

    def _toggle_workflow(self, agent_id: str, workflow_id: str, on: bool):
        agent = self.store.get_agent(agent_id)
        for wf in agent["workflows"]:
            if wf["id"] == workflow_id:
                wf["enabled"] = on
        self.store.set_workflows(agent_id, agent["workflows"])

    def _edit_workflows(self, agent):
        if WorkflowDialog(self.store, self.store.get_agent(agent["id"]), self).exec():
            self._render_agents()

    def _delete_agent(self, agent_id: str):
        answer = QMessageBox.question(
            self, "Delete agent", "Delete this agent? Requests already in progress will stall.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_agent(agent_id)
            self._refresh_all()

    # ------------------------------------------------------------ requests
    def _render_requests(self):
        _clear(self.request_list)
        rows = self.store.list_requests(limit=12)
        if not rows:
            self.request_list.addWidget(label(
                "Nothing yet. Requests appear here when employees message their agents.", "caption", True))
            return
        for req in rows:
            who = (self.store.get_employee(req["requester_id"]) or {}).get("name", "?")
            code = request_code(req["kind"], req["id"])
            line = QHBoxLayout()
            text = f"{code}  {who}: {self.engine._summary(req)}"
            if req["status"] == "pending" and req["approver_id"]:
                text += f"  (waiting for {(self.store.get_employee(req['approver_id']) or {}).get('name', '?')})"
            line.addWidget(label(text, "muted", True), 1)
            line.addWidget(Badge(req["status"], STATUS_TONE.get(req["status"], "neutral")))
            if req["status"] == "pending":
                for caption, variant, ok in (("Approve", "success", True), ("Reject", "danger", False)):
                    btn = IconButton("tick" if ok else "x", caption, variant, 14)
                    btn.clicked.connect(lambda _=False, r=req["id"], a=ok: self._admin_decide(r, a))
                    line.addWidget(btn)
            if req["status"] == "stalled":
                retry = IconButton("play", "Retry", "outline", 14, "Resume after fixing the organisation chart")
                retry.clicked.connect(lambda _=False, r=req["id"]: (self.engine.retry_stalled(r), self._refresh_live()))
                line.addWidget(retry)
            if req["status"] in ("pending", "collecting", "stalled"):
                cancel = IconButton("x", "", "icon", 16, "Cancel request")
                cancel.clicked.connect(lambda _=False, r=req["id"]: (self.engine.cancel(r), self._refresh_live()))
                line.addWidget(cancel)
            holder = QWidget()
            holder.setLayout(line)
            self.request_list.addWidget(holder)

    def _admin_decide(self, request_id: int, approved: bool):
        verb = "approve" if approved else "reject"
        answer = QMessageBox.question(
            self, "Administrator override",
            f"Decide on behalf of the assigned approver? This will {verb} the request and is recorded "
            "in the audit log as an administrator action.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.engine.decide(request_id, approved, "decided by administrator")
            self._refresh_live()
