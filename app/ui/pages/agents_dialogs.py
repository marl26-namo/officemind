"""Dialogs used by the AI Agents page: employee, workflow editor, channel settings."""
from __future__ import annotations

import json

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QSpinBox, QVBoxLayout, QStackedWidget, QPushButton,
    QTabWidget, QWidget,
)

from ...agents.channels import (SECRET_NAMES, ChannelConfig, ChannelSecrets, MAIL_PROVIDERS,
                                provider_names)
from ...agents.routines import KINDS, ai_routines, external_steps
from ...agents.store import CHANNELS, OrgStore, ValidationError
from ...agents.workflows import TEMPLATES, WorkflowError, validate_workflows, template_for


def _buttons(dialog: QDialog) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class RoutinesEditor(QWidget):
    """The ordered steps an employee does for each routine.

    Knowledge and Document steps stay in the AI agent. Messaging, Payment and
    Integration steps become nodes in the editor after the AI agent.
    """
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: list[dict] = []
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        hint = QLabel("Add each routine as the steps the person does in order. Knowledge and "
                      "Document steps stay inside the AI agent; Messaging, Payment and "
                      "Integration steps become nodes after it.")
        hint.setWordWrap(True)
        col.addWidget(hint)
        self.holder = QWidget()
        self.holder_col = QVBoxLayout(self.holder)
        self.holder_col.setContentsMargins(0, 0, 0, 0)
        self.holder_col.setSpacing(10)
        col.addWidget(self.holder)
        add = QPushButton("+  Add routine")
        add.clicked.connect(lambda: self.add_routine())
        col.addWidget(add, 0)

    # ---- reading / writing
    def set(self, routines: list[dict] | None) -> None:
        self._quiet = True
        for card in self._cards:
            card["card"].setParent(None)
            card["card"].deleteLater()
        self._cards = []
        for routine in routines or []:
            self.add_routine(routine)
        self._quiet = False

    def get(self) -> list[dict]:
        out = []
        for card in self._cards:
            steps = [{"text": text.text().strip(), "kind": kind.currentData()}
                     for text, kind, _ in card["steps"] if text.text().strip()]
            name = card["name"].text().strip()
            if name or steps:
                out.append({"id": card["id"], "name": name or "Routine", "steps": steps})
        return out

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    # ---- building
    def add_routine(self, routine: dict | None = None) -> None:
        # Older flows and some AI plans keep a routine as one plain line of text.
        if isinstance(routine, str):
            routine = {"name": routine}
        routine = routine if isinstance(routine, dict) else {}
        card = QWidget()
        box = QVBoxLayout(card)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        head = QHBoxLayout()
        name = QLineEdit(routine.get("name", ""))
        name.setPlaceholderText("Routine name, e.g. Write a meeting document")
        name.textChanged.connect(lambda *_: self._emit())
        remove = QPushButton("Remove")
        head.addWidget(name, 1)
        head.addWidget(remove)
        box.addLayout(head)
        steps_box = QVBoxLayout()
        steps_box.setSpacing(4)
        box.addLayout(steps_box)
        entry = {"id": routine.get("id") or "", "card": card, "name": name, "steps": [],
                 "steps_box": steps_box}
        self._cards.append(entry)
        remove.clicked.connect(lambda: self._remove_routine(entry))
        add_step = QPushButton("+  Add step")
        add_step.clicked.connect(lambda: self._add_step(entry))
        box.addWidget(add_step, 0)
        for step in routine.get("steps", []):
            self._add_step(entry, step)
        if not routine:
            self._add_step(entry)
        self.holder_col.addWidget(card)
        self._emit()

    def _add_step(self, entry: dict, step: dict | None = None) -> None:
        if isinstance(step, str):
            step = {"text": step}
        step = step if isinstance(step, dict) else {}
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        text = QLineEdit(step.get("text", ""))
        text.setPlaceholderText("What the person does in this step")
        text.textChanged.connect(lambda *_: self._emit())
        kind = QComboBox()
        for k in KINDS:
            kind.addItem(k, k)
        kind.setCurrentIndex(max(0, kind.findData(step.get("kind", "Knowledge"))))
        kind.currentIndexChanged.connect(lambda *_: self._emit())
        drop = QPushButton("−")
        drop.setFixedWidth(30)
        line.addWidget(text, 1)
        line.addWidget(kind)
        line.addWidget(drop)
        entry["steps_box"].addWidget(row)
        entry["steps"].append((text, kind, row))
        drop.clicked.connect(lambda: self._remove_step(entry, (text, kind, row)))
        self._emit()

    def _remove_step(self, entry: dict, step: tuple) -> None:
        entry["steps"] = [s for s in entry["steps"] if s[2] is not step[2]]
        step[2].setParent(None)
        step[2].deleteLater()
        self._emit()

    def _remove_routine(self, entry: dict) -> None:
        self._cards = [c for c in self._cards if c is not entry]
        entry["card"].setParent(None)
        entry["card"].deleteLater()
        self._emit()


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
        self.ai_provider = QComboBox()
        self.ai_provider.addItem("None (set later)", "")
        from app.services.ai import provider_choices
        for name, pid in provider_choices():
            self.ai_provider.addItem(name, pid)
        self.ai_provider.setToolTip("Add AI providers under Integrations → AI provider.")
        f1.addRow("Employee", self.employee); f1.addRow("Starting role", self.role)
        f1.addRow("AI provider", self.ai_provider)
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
            emp = self.store.get_employee(self.employee.currentData()) or {}
            routines = emp.get("routines") or []
            self.summary.setText(
                f"Employee: {person}\nRole: {role}\nAI provider: {self.ai_provider.currentText()}\n"
                f"Starter workflows: {len(template_for(role))}\n"
                f"Routines: {len(routines)}  ·  {len(ai_routines(routines))} learned by the AI  ·  "
                f"{len(external_steps(routines))} integration step(s)")
        if self._step == 2:
            emp = self.store.get_employee(self.employee.currentData()) or {}
            routines = emp.get("routines") or []
            if routines:
                self.summary.setText(
                    "The agent will start with this employee's routines. Knowledge steps stay "
                    "inside the AI agent; messaging, payment and integration steps become nodes "
                    "in the Editor tab.")
            else:
                self.summary.setText(
                    "This employee has no routines yet. Add them when you edit the employee so "
                    "the agent knows each step of their work.")

    def _back(self): self._step = max(0, self._step - 1); self._sync()

    def _next(self):
        if self._step == 0 and self.employee.currentData() is None:
            QMessageBox.warning(self, "Employee required", "Add an employee before creating an agent."); return
        if self._step < 2:
            self._step += 1; self._sync(); return
        try:
            self.store.create_agent(self.employee.currentData(), self.role.currentText().strip() or "Custom", template_for(self.role.currentText().strip()), ai_provider_id=self.ai_provider.currentData() or "")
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
        self.routines = RoutinesEditor()
        self.routines.set((employee or {}).get("routines") or [])
        for caption, widget in (("Name", self.name), ("Position", self.position),
                                ("Department", self.department), ("Email", self.email),
                                ("Phone / messaging number", self.phone), ("Reports to", self.manager),
                                ("Contact them by", self.channel),
                                ("Annual leave days left", self.leave),
                                ("Work routines", self.routines)):
            form.addRow(caption, widget)
        self.setMinimumWidth(620)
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
                annual_leave_days=self.leave.value(), routines=self.routines.get())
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
    """Email and messaging (WhatsApp, SMS, Telegram or any custom API) settings. Passwords/tokens go to the secure store."""

    def __init__(self, store: OrgStore, parent=None, workspace=None):
        super().__init__(parent)
        self.store = store
        # Inside a project the passwords live in the project (encrypted) and travel in its backup.
        self.workspace = workspace
        self.project_secrets = ChannelSecrets(workspace) if workspace is not None else None
        self.cfg = ChannelConfig.load(store, workspace=workspace)
        self.setWindowTitle("Channels")
        self.setMinimumSize(540, 520)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.fields: dict[str, QLineEdit] = {}

        email_out = QWidget()
        email_out_form = QFormLayout(email_out)
        self.provider = QComboBox()
        self.provider.addItem("Choose your mail service", "")
        for name in provider_names():
            self.provider.addItem(name, name)
        if self.cfg.mail_provider:
            self.provider.setCurrentIndex(max(0, self.provider.findData(self.cfg.mail_provider)))
        self.provider.currentIndexChanged.connect(self._provider_changed)
        email_out_form.addRow("Mail service", self.provider)
        self.provider_help = QLabel("")
        self.provider_help.setWordWrap(True)
        self.provider_help.setObjectName("Caption")
        email_out_form.addRow("", self.provider_help)
        self._show_provider_help(self.cfg.mail_provider)
        email_out_form.addRow("SMTP server", self._field("smtp_host"))
        email_out_form.addRow("SMTP user", self._field("smtp_user"))
        email_out_form.addRow("Send mail as", self._field("mail_from"))
        self.smtp_port = QSpinBox()
        self.smtp_port.setRange(1, 65535)
        self.smtp_port.setValue(self.cfg.smtp_port)
        email_out_form.addRow("SMTP port", self.smtp_port)
        self.security = QComboBox()
        self.security.addItems(["starttls", "ssl", "none"])
        self.security.setCurrentText(self.cfg.smtp_security)
        email_out_form.addRow("SMTP security", self.security)
        self.secret_fields: dict[str, QLineEdit] = {}
        self._secret_field(email_out_form, "smtp_password", "SMTP password")
        self.tabs.addTab(email_out, "1. Email out")

        email_in = QWidget()
        email_in_form = QFormLayout(email_in)
        email_in_form.addRow("IMAP server", self._field("imap_host"))
        self.imap_port = QSpinBox()
        self.imap_port.setRange(1, 65535)
        self.imap_port.setValue(self.cfg.imap_port)
        email_in_form.addRow("IMAP port", self.imap_port)
        self.imap_security = QComboBox()
        self.imap_security.addItems(["ssl", "starttls", "none"])
        self.imap_security.setCurrentText(self.cfg.imap_security)
        email_in_form.addRow("IMAP security", self.imap_security)
        email_in_form.addRow("Mailbox folder", self._field("imap_folder"))
        email_in_form.addRow("IMAP user (the agents' mailbox)",
                             self._field("imap_user"))
        self._secret_field(email_in_form, "imap_password", "IMAP password")
        self.require_auth = QCheckBox("Only accept mail that passed SPF/DKIM (recommended)")
        self.require_auth.setChecked(self.cfg.require_mail_auth)
        email_in_form.addRow("", self.require_auth)
        self.tabs.addTab(email_in, "2. Email in")

        whatsapp = QWidget()
        whatsapp_form = QFormLayout(whatsapp)
        self.messaging = QComboBox()
        self.messaging.addItem("Built-in WhatsApp Cloud settings below", "")
        from app.agents.channels import messaging_choices
        for name, rid in messaging_choices():
            self.messaging.addItem(name, rid)
        self.messaging.setCurrentIndex(max(0, self.messaging.findData(self.cfg.messaging_integration_id)))
        whatsapp_form.addRow("Send messages through", self.messaging)
        whatsapp_form.addRow("WhatsApp phone number ID",
                             self._field("whatsapp_phone_id"))
        whatsapp_form.addRow("Webhook listen address",
                             self._field("webhook_host"))
        self.webhook_port = QSpinBox()
        self.webhook_port.setRange(1, 65535)
        self.webhook_port.setValue(self.cfg.webhook_port)
        whatsapp_form.addRow("Webhook port", self.webhook_port)
        self._secret_field(whatsapp_form, "whatsapp_token", "WhatsApp access token")
        self._secret_field(whatsapp_form, "whatsapp_app_secret", "WhatsApp app secret")
        self._secret_field(whatsapp_form, "whatsapp_verify_token", "WhatsApp verify token")
        self.tabs.addTab(whatsapp, "3. Messaging")

        note = QLabel(
            "One mailbox sets up both sending (SMTP) and receiving (IMAP); Gmail, Google "
            "Workspace, Outlook, Yahoo, iCloud, Zoho, Fastmail, Proton Bridge and any own server "
            "are supported. Passwords are kept in this project, encrypted with the project key, "
            "so a project backup carries them. Outside a project they fall back to Windows "
            "Credential Manager. Restart the service after changing channels. Meta must reach "
            "the webhook over HTTPS: expose it through a reverse proxy or tunnel, never by "
            "opening the listen address to the internet directly.")
        note.setWordWrap(True)
        root = QVBoxLayout(self)
        root.addWidget(self.tabs, 1)
        root.addWidget(note)
        root.addWidget(_buttons(self))

    def _field(self, key: str) -> QLineEdit:
        edit = QLineEdit(str(getattr(self.cfg, key)))
        self.fields[key] = edit
        return edit

    def _show_provider_help(self, name: str) -> None:
        self.provider_help.setText((MAIL_PROVIDERS.get(name) or {}).get("help", ""))
        self.provider_help.setVisible(bool(name))

    def _provider_changed(self, _index: int) -> None:
        """Fill the servers for the chosen mail service; every field stays editable."""
        name = self.provider.currentData() or ""
        self._show_provider_help(name)
        preset = MAIL_PROVIDERS.get(name) or {}
        for key in ("smtp_host", "imap_host"):
            if preset.get(key) and key in self.fields:
                self.fields[key].setText(preset[key])
        if preset.get("smtp_port"):
            self.smtp_port.setValue(int(preset["smtp_port"]))
        if preset.get("smtp_security"):
            self.security.setCurrentText(preset["smtp_security"])
        if preset.get("imap_port"):
            self.imap_port.setValue(int(preset["imap_port"]))
        if preset.get("imap_security"):
            self.imap_security.setCurrentText(preset["imap_security"])

    def _secret_field(self, form: QFormLayout, key: str, caption: str) -> None:
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText("saved - leave blank to keep"
                                if self.cfg.secrets.get(key) else "not set")
        self.secret_fields[key] = edit
        form.addRow(caption, edit)

    def accept(self) -> None:
        cfg = self.cfg
        for key, edit in self.fields.items():
            setattr(cfg, key, edit.text().strip())
        cfg.smtp_port, cfg.smtp_security = self.smtp_port.value(), self.security.currentText()
        cfg.imap_port, cfg.imap_security = self.imap_port.value(), self.imap_security.currentText()
        cfg.mail_provider = self.provider.currentData() or ""
        cfg.webhook_port, cfg.require_mail_auth = self.webhook_port.value(), self.require_auth.isChecked()
        cfg.messaging_integration_id = self.messaging.currentData() or ""
        cfg.save(self.store)
        entered = {key: edit.text().strip() for key, edit in self.secret_fields.items() if edit.text()}
        if self.project_secrets is not None:
            # In the project: encrypted with the project key and inside its backup.
            if entered:
                self.project_secrets.save(entered)
            cfg.secrets.update(self.project_secrets.all())
        elif entered:
            failed = []
            from ...services.credentials import save_provider_key
            for key, value in entered.items():
                try:
                    save_provider_key(SECRET_NAMES[key], value)
                    cfg.secrets[key] = value
                except (OSError, ValueError):
                    failed.append(SECRET_NAMES[key])
            if failed:
                QMessageBox.information(
                    self, "Secrets not saved",
                    "Secure storage isn't available here. Set these environment variables instead: "
                    + ", ".join(failed))
        problems = cfg.mail_problems()
        if problems and (entered or cfg.mail_provider):
            QMessageBox.information(self, "Mail is not ready yet", "\n• ".join([""] + problems))
        # A ready mailbox or WhatsApp number becomes a workflow node straight away.
        try:
            from ..integration_hub import get_hub
            get_hub().refresh_channels()
        except Exception:            # the dialog also works without a running window (tests)
            pass
        super().accept()
