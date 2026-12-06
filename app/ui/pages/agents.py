"""Role-based AI agents with locally saved owner approval routing."""
import json
import re
import uuid

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from ...data.sample import EXECUTIONS
from ..widgets import Badge, Card, IconButton, PageHeader, Toggle, label, scrolled


def _workflow_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


WORKFLOW_NAMES = list(dict.fromkeys(execution[1] for execution in EXECUTIONS))
AVAILABLE_WORKFLOWS = [("", "Unassigned")] + [
    (_workflow_id(name), name) for name in WORKFLOW_NAMES
]


class AgentsPage(QWidget):
    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        self.settings = settings if settings is not None else QSettings("OfficeMind", "OfficeMindAI")
        self.agents = self._load_agents()

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        col.setSpacing(16)
        col.addWidget(PageHeader(
            "AI Agents",
            "Create role-based assistants, assign one agent per workflow, and route approvals to the work owner.",
        ))

        owner = Card(18, 12)
        owner.body.addWidget(label("Work owner contact", "h2"))
        owner.body.addWidget(label(
            "Choose where approval requests should go. Contact details are saved on this PC.",
            "caption",
            True,
        ))
        contacts = QHBoxLayout()
        self.owner_email = QLineEdit(self.settings.value("agents/owner_email", ""))
        self.owner_email.setPlaceholderText("Owner email address")
        self.owner_whatsapp = QLineEdit(self.settings.value("agents/owner_whatsapp", ""))
        self.owner_whatsapp.setPlaceholderText("WhatsApp number, including country code")
        contacts.addWidget(self.owner_email, 1)
        contacts.addWidget(self.owner_whatsapp, 1)
        owner.body.addLayout(contacts)
        route = QHBoxLayout()
        route.addWidget(label("Send approval requests by", "muted"))
        self.channel = QComboBox()
        self.channel.addItems(["Email", "WhatsApp", "Both"])
        self.channel.setCurrentText(self.settings.value("agents/approval_channel", "Email"))
        route.addWidget(self.channel)
        route.addStretch()
        self.save_owner = IconButton("tick", "Save owner contact", "primary", 14)
        self.save_owner.clicked.connect(self._save_owner)
        route.addWidget(self.save_owner)
        owner.body.addLayout(route)
        owner.body.addWidget(label(
            "Live delivery requires the matching email or WhatsApp integration to be connected.",
            "caption",
            True,
        ))
        col.addWidget(owner)

        create = Card(18, 12)
        create.body.addWidget(label("Create an agent", "h2"))
        fields = QHBoxLayout()
        self.agent_name = QLineEdit()
        self.agent_name.setPlaceholderText("Agent name")
        self.agent_role = QComboBox()
        self.agent_role.setEditable(True)
        self.agent_role.addItems(["Designer", "HR", "Secretary", "Finance", "Operations"])
        self.agent_role.setCurrentText("Designer")
        fields.addWidget(self.agent_name, 1)
        fields.addWidget(self.agent_role, 1)
        create.body.addLayout(fields)

        self.agent_purpose = QLineEdit()
        self.agent_purpose.setPlaceholderText("What work should this agent handle?")
        create.body.addWidget(self.agent_purpose)
        options = QHBoxLayout()
        self.require_approval = Toggle(True)
        options.addWidget(self.require_approval)
        options.addWidget(label("Ask the work owner before taking important actions", "muted"))
        options.addStretch()
        create_btn = IconButton("plus", "Create agent", "primary", 14)
        create_btn.clicked.connect(self._create_agent)
        options.addWidget(create_btn)
        create.body.addLayout(options)
        col.addWidget(create)

        self.agent_list_card = Card(18, 12)
        self.agent_list_card.body.addWidget(label("Your agents", "h2"))
        self.agent_list = QVBoxLayout()
        self.agent_list.setSpacing(10)
        self.agent_list_card.body.addLayout(self.agent_list)
        col.addWidget(self.agent_list_card)
        col.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))
        self._render_agents()

    def _load_agents(self) -> list[dict[str, str | bool]]:
        raw = self.settings.value("agents/list", "[]")
        try:
            data = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
        if not isinstance(data, list):
            return []
        agents = []
        for item in data:
            if not isinstance(item, dict):
                continue
            if not all(isinstance(item.get(key), str)
                       for key in ("id", "name", "role", "purpose")):
                continue
            if not isinstance(item.get("approval_required"), bool):
                continue
            agent = dict(item)
            workflow_id = agent.get("workflow_id", "")
            agent["workflow_id"] = (
                workflow_id if isinstance(workflow_id, str)
                and workflow_id in {key for key, _ in AVAILABLE_WORKFLOWS}
                else ""
            )
            agents.append(agent)
        return agents

    def _save_agents(self):
        self.settings.setValue("agents/list", json.dumps(self.agents))

    def _save_owner(self):
        channel = self.channel.currentText()
        email = self.owner_email.text().strip()
        whatsapp = self.owner_whatsapp.text().strip()
        if channel in ("Email", "Both") and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            QMessageBox.warning(self, "Email required", "Enter a valid work-owner email address.")
            return
        digits = re.sub(r"\D", "", whatsapp)
        if channel in ("WhatsApp", "Both") and not 7 <= len(digits) <= 15:
            QMessageBox.warning(
                self,
                "WhatsApp number required",
                "Enter the work owner's WhatsApp number with its country code.",
            )
            return

        self.settings.setValue("agents/owner_email", email)
        self.settings.setValue("agents/owner_whatsapp", whatsapp)
        self.settings.setValue("agents/approval_channel", channel)
        QMessageBox.information(self, "Owner contact saved", "The approval route has been saved on this PC.")

    def _create_agent(self):
        name = self.agent_name.text().strip()
        role = self.agent_role.currentText().strip()
        purpose = self.agent_purpose.text().strip()
        if not name or not role:
            QMessageBox.warning(self, "Missing agent details", "Enter an agent name and role.")
            return
        if not purpose:
            QMessageBox.warning(self, "Missing responsibilities", "Describe the work this agent should handle.")
            return

        self.agents.append({
            "id": uuid.uuid4().hex,
            "name": name,
            "role": role,
            "purpose": purpose,
            "approval_required": self.require_approval.isChecked(),
            "workflow_id": "",
        })
        self._save_agents()
        self.agent_name.clear()
        self.agent_purpose.clear()
        self._render_agents()

    def _remove_agent(self, agent_id: str):
        self.agents = [agent for agent in self.agents if agent["id"] != agent_id]
        self._save_agents()
        self._render_agents()

    def _assign_workflow(self, agent_id: str, workflow_id: str):
        current_agent = next((agent for agent in self.agents if agent["id"] == agent_id), None)
        if current_agent is None:
            return
        assigned_agent = next((
            agent for agent in self.agents
            if agent["id"] != agent_id and agent["workflow_id"] == workflow_id
            and workflow_id
        ), None)
        if assigned_agent:
            answer = QMessageBox.question(
                self,
                "Workflow already assigned",
                f"{assigned_agent['name']} is assigned to this workflow. "
                f"Assign it to {current_agent['name']} instead?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._render_agents()
                return
            assigned_agent["workflow_id"] = ""
        current_agent["workflow_id"] = workflow_id
        self._save_agents()
        self._render_agents()

    def _render_agents(self):
        while self.agent_list.count():
            item = self.agent_list.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        if not self.agents:
            self.agent_list.addWidget(label(
                "No agents yet. Create a designer, HR, secretary, or custom-role agent above.",
                "caption",
                True,
            ))
            return

        for agent in self.agents:
            card = Card(14, 8)
            top = QHBoxLayout()
            details = QVBoxLayout()
            details.setSpacing(3)
            details.addWidget(label(agent["name"], "h2"))
            details.addWidget(label(agent["purpose"], "muted", True))
            top.addLayout(details, 1)
            top.addWidget(Badge(agent["role"], "accent"), 0, Qt.AlignmentFlag.AlignTop)
            remove = IconButton("x", "", "icon", 16, "Remove agent")
            remove.clicked.connect(lambda _=False, key=agent["id"]: self._remove_agent(key))
            top.addWidget(remove, 0, Qt.AlignmentFlag.AlignTop)
            card.body.addLayout(top)
            assignment = QHBoxLayout()
            assignment.addWidget(label("Automation workflow", "caption"))
            workflow = QComboBox()
            for workflow_id, workflow_name in AVAILABLE_WORKFLOWS:
                workflow.addItem(workflow_name, workflow_id)
            workflow.setCurrentIndex(max(0, workflow.findData(agent["workflow_id"])))
            workflow.currentIndexChanged.connect(
                lambda index, key=agent["id"], selector=workflow:
                self._assign_workflow(key, selector.itemData(index)))
            assignment.addWidget(workflow, 1)
            card.body.addLayout(assignment)
            card.body.addWidget(label(self._approval_summary(agent), "caption", True))
            self.agent_list.addWidget(card)

    def _approval_summary(self, agent: dict[str, str | bool]) -> str:
        if not agent["approval_required"]:
            return "Can act without owner approval"
        channel = self.settings.value("agents/approval_channel", "Email")
        if channel == "Email":
            contact = self.settings.value("agents/owner_email", "")
        elif channel == "WhatsApp":
            contact = self.settings.value("agents/owner_whatsapp", "")
        else:
            email = self.settings.value("agents/owner_email", "")
            whatsapp = self.settings.value("agents/owner_whatsapp", "")
            contact = ", ".join(value for value in (email, whatsapp) if value)
        if not contact:
            return "Owner approval required · configure owner contact above"
        return f"Owner approval required · {channel} · {contact}"
