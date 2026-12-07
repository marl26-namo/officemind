"""Dialogs used by the AI Agents page: employee, workflow editor, channel settings."""
from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QSpinBox, QVBoxLayout, QStackedWidget, QPushButton, QWidget,
)

from ...agents.channels import SECRET_NAMES, ChannelConfig
from ...agents.store import CHANNELS, OrgStore, ValidationError
from ...agents.workflows import TEMPLATES, WorkflowError, validate_workflows, template_for


def _buttons(dialog: QDialog) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class AgentSetupDialog(QDialog):
    """Three-step guided setup for creating an organisation AI agent."""
    def __init__(self, store: OrgStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Create AI agent")
        self.setMinimumSize(540, 430)
        self.stack = QStackedWidget()
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.addWidget(QLabel("Create an AI agent"))
        self.progress = QLabel("STEP 1 OF 3  ·  Assign employee")
        self.progress.setObjectName("SectionLabel")
        root.addWidget(self.progress)
        people = store.list_employees()
        first = QWidget(); f1 = QFormLayout(first)
        self.employee = QComboBox()
        for person in people:
            self.employee.addItem(f"{person['name']} — {person['position']}", person['id'])
        self.role = QComboBox(); self.role.setEditable(True); self.role.addItems([*TEMPLATES, "Custom"]); self.role.setCurrentText("Secretary")
        f1.addRow("Employee", self.employee); f1.addRow("Starting role", self.role)
        second = QWidget(); f2 = QVBoxLayout(second)
        f2.addWidget(QLabel("Review the agent setup"))
        self.summary = QLabel(); self.summary.setWordWrap(True); f2.addWidget(self.summary)
        f2.addWidget(QLabel("The selected role supplies starter workflows. You can customise each workflow after creation."))
        third = QWidget(); f3 = QVBoxLayout(third)
        f3.addWidget(QLabel("Ready to create this agent?"))
        f3.addWidget(QLabel("The agent will be linked to the employee's contact details and will appear in Your agents."))
        for page in (first, second, third): self.stack.addWidget(page)
        root.addWidget(self.stack, 1)
        buttons = QHBoxLayout(); self.cancel = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel); self.cancel.rejected.connect(self.reject)
        self.back = QPushButton("Back"); self.back.clicked.connect(self._back)
        self.next = QPushButton("Continue"); self.next.clicked.connect(self._next)
        buttons.addWidget(self.cancel); buttons.addStretch(); buttons.addWidget(self.back); buttons.addWidget(self.next); root.addLayout(buttons)
        self._step = 0; self._sync()

    def _sync(self):
        self.stack.setCurrentIndex(self._step)
        self.progress.setText(("STEP 1 OF 3  ·  Assign employee", "STEP 2 OF 3  ·  Review workflows", "STEP 3 OF 3  ·  Confirm")[self._step])
        self.back.setVisible(self._step > 0)
        self.next.setText("Create agent" if self._step == 2 else "Continue")
        if self._step == 1:
            person = self.employee.currentText() or "No employee selected"
            role = self.role.currentText().strip() or "Custom"
            self.summary.setText(f"Employee: {person}\nRole: {role}\nStarter workflows: {len(template_for(role))}")

    def _back(self): self._step = max(0, self._step - 1); self._sync()

    def _next(self):
        if self._step == 0 and self.employee.currentData() is None:
            QMessageBox.warning(self, "Employee required", "Add an employee before creating an agent."); return
        if self._step < 2:
            self._step += 1; self._sync(); return
        try:
            self.store.create_agent(self.employee.currentData(), self.role.currentText().strip() or "Custom", template_for(self.role.currentText().strip()))
        except ValidationError as exc:
            QMessageBox.warning(self, "Can't create agent", str(exc)); return
        self.accept()


class EmployeeDialog(QDialog):
    """Add or edit a person. Their email / phone are what their agent is linked to."""

    def __init__(self, store: OrgStore, employee: dict | None = None, parent=None):
        super().__init__(parent)
        self.store, self.employee = store, employee
        self.setWindowTitle("Edit employee" if employee else "Add employee")
        self.setMinimumWidth(420)
        form = QFormLayout()
        self.name = QLineEdit(employee["name"] if employee else "")
        self.position = QLineEdit(employee["position"] if employee else "")
        self.position.setPlaceholderText("e.g. Secretary, Finance Officer, Director")
        self.department = QLineEdit(employee["department"] if employee else "")
        self.email = QLineEdit((employee or {}).get("email") or "")
        self.phone = QLineEdit((employee or {}).get("phone") or "")
        self.phone.setPlaceholderText("With country code, e.g. 265888123456")
        self.manager = QComboBox()
        self.manager.addItem("No manager (top of the organisation)", "")
        for person in store.list_employees():
            if not employee or person["id"] != employee["id"]:
                self.manager.addItem(f"{person['name']} - {person['position']}", person["id"])
        if employee:
            self.manager.setCurrentIndex(max(0, self.manager.findData(employee["manager_id"] or "")))
        self.channel = QComboBox()
        self.channel.addItems(["email", "whatsapp", "both"])
        if employee:
            self.channel.setCurrentText(employee["channel"])
        self.leave = QDoubleSpinBox()
        self.leave.setRange(0, 365)
        current = store.balance(employee["id"], "annual") if employee else None
        self.leave.setValue(21 if current is None else current)
        for caption, widget in (("Name", self.name), ("Position", self.position),
                                ("Department", self.department), ("Email", self.email),
                                ("Phone / WhatsApp", self.phone), ("Reports to", self.manager),
                                ("Contact them by", self.channel),
                                ("Annual leave days left", self.leave)):
            form.addRow(caption, widget)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(_buttons(self))

    def accept(self) -> None:
        try:
            self.store.save_employee(
                emp_id=self.employee["id"] if self.employee else None,
                name=self.name.text(), position=self.position.text(), department=self.department.text(),
                email=self.email.text(), phone=self.phone.text(),
                manager_id=self.manager.currentData() or None, channel=self.channel.currentText(),
                annual_leave_days=self.leave.value())
        except ValidationError as exc:
            QMessageBox.warning(self, "Can't save employee", str(exc))
            return
        super().accept()


class WorkflowDialog(QDialog):
    """Edit one agent's workflows as JSON, validated before it is saved."""

    def __init__(self, store: OrgStore, agent: dict, parent=None):
        super().__init__(parent)
        self.store, self.agent = store, agent
        self.setWindowTitle(f"Workflows - {agent['name']}")
        self.resize(640, 560)
        root = QVBoxLayout(self)
        hint = QLabel("Each workflow is a list of steps: collect, check_balance, approve, notify, "
                      "forward, record. Approvers: manager:N, role:Name, employee:ID, requester, top. "
                      "Add \"when\": {\"field\": \"amount\", \"op\": \"gte\", \"value\": 1000, "
                      "\"currency\": \"USD\"} to an approve step to make it conditional.")
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.editor = QPlainTextEdit(json.dumps(agent["workflows"], indent=2))
        root.addWidget(self.editor, 1)
        root.addWidget(_buttons(self))

    def accept(self) -> None:
        try:
            flows = validate_workflows(json.loads(self.editor.toPlainText()))
        except json.JSONDecodeError as exc:
            QMessageBox.warning(self, "Invalid JSON", f"Line {exc.lineno}: {exc.msg}")
            return
        except WorkflowError as exc:
            QMessageBox.warning(self, "Workflow problem", str(exc))
            return
        self.store.set_workflows(self.agent["id"], flows)
        super().accept()


class ChannelsDialog(QDialog):
    """Email and WhatsApp connection settings. Passwords/tokens go to the secure store."""

    def __init__(self, store: OrgStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.cfg = ChannelConfig.load(store)
        self.setWindowTitle("Channels")
        self.setMinimumWidth(480)
        form = QFormLayout()
        self.fields: dict[str, QLineEdit] = {}
        for key, caption in (("smtp_host", "SMTP server"), ("smtp_user", "SMTP user"),
                             ("mail_from", "Send mail as"), ("imap_host", "IMAP server"),
                             ("imap_user", "IMAP user (the agents' mailbox)"),
                             ("whatsapp_phone_id", "WhatsApp phone number ID"),
                             ("webhook_host", "Webhook listen address")):
            self.fields[key] = QLineEdit(str(getattr(self.cfg, key)))
            form.addRow(caption, self.fields[key])
        self.smtp_port = QSpinBox()
        self.smtp_port.setRange(1, 65535)
        self.smtp_port.setValue(self.cfg.smtp_port)
        self.security = QComboBox()
        self.security.addItems(["starttls", "ssl", "none"])
        self.security.setCurrentText(self.cfg.smtp_security)
        self.webhook_port = QSpinBox()
        self.webhook_port.setRange(1, 65535)
        self.webhook_port.setValue(self.cfg.webhook_port)
        self.require_auth = QCheckBox("Only accept mail that passed SPF/DKIM (recommended)")
        self.require_auth.setChecked(self.cfg.require_mail_auth)
        form.addRow("SMTP port", self.smtp_port)
        form.addRow("SMTP security", self.security)
        form.addRow("Webhook port", self.webhook_port)
        form.addRow("", self.require_auth)
        self.secret_fields: dict[str, QLineEdit] = {}
        for key, caption in (("smtp_password", "SMTP password"), ("imap_password", "IMAP password"),
                             ("whatsapp_token", "WhatsApp access token"),
                             ("whatsapp_app_secret", "WhatsApp app secret"),
                             ("whatsapp_verify_token", "WhatsApp verify token")):
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setPlaceholderText("saved - leave blank to keep" if self.cfg.secrets.get(key) else "not set")
            self.secret_fields[key] = edit
            form.addRow(caption, edit)
        note = QLabel("Secrets are stored in Windows Credential Manager (or set the matching "
                      "OFFICEMIND_* environment variable). Restart the service after changing channels. "
                      "Meta must reach the webhook over HTTPS: expose it through a reverse proxy or "
                      "tunnel, never by opening the listen address to the internet directly.")
        note.setWordWrap(True)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(note)
        root.addWidget(_buttons(self))

    def accept(self) -> None:
        cfg = self.cfg
        for key, edit in self.fields.items():
            setattr(cfg, key, edit.text().strip())
        cfg.smtp_port, cfg.smtp_security = self.smtp_port.value(), self.security.currentText()
        cfg.webhook_port, cfg.require_mail_auth = self.webhook_port.value(), self.require_auth.isChecked()
        cfg.save(self.store)
        failed = []
        from ...services.credentials import save_provider_key
        for key, edit in self.secret_fields.items():
            if edit.text():
                try:
                    save_provider_key(SECRET_NAMES[key], edit.text())
                except (OSError, ValueError):
                    failed.append(SECRET_NAMES[key])
        if failed:
            QMessageBox.information(
                self, "Secrets not saved",
                "Secure storage isn't available here. Set these environment variables instead: "
                + ", ".join(failed))
        super().accept()
