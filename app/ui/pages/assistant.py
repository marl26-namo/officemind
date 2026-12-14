"""AI assistant: conversation list, provider-backed chat, and composer.

When the workspace has governed connectors, an instruction is first given to the
operations runtime: it plans a validated operation, prepares a proposal and, for a
read, runs and verifies it. A write stops at the native system's authorization.
Without connectors, or when the instruction is not an operation, the assistant
answers as a normal chat.
"""
import json

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QVBoxLayout, QWidget,
)

from ...agents import channels
from ...ops import OperationsRuntime
from ...ops import ParseError
from ...services import skills, workflow_ai
from ...services.ai import AIError, generate_reply, provider_choices
from ...services.ai_tools import Toolbox
from ...services.chat_store import ChatStore
from ...services.tool_chat import ToolChat
from ..icons import node_pixmap
from ..integration_hub import get_hub
from ..ops_hub import get_ops_hub
from ..theme import theme
from ..widgets import (
    Avatar, Badge, Card, IconButton, IconLabel, divider, label, scrolled,
)

SUGGESTIONS = [
    "Summarise unread invoices every morning",
    "Reply to customer messages",
    "Draft a monthly report",
    "Create a polished report, spreadsheet or PDF with Python",
]

PLAN: list = []   # filled from the person's own integrations; nothing is preset


class OpsPlanWorker(QThread):
    """Plan and prepare one operation from an instruction. Never approves a write."""
    planned = Signal(object)
    failed = Signal(str)          # not a clear operation: answer as normal chat
    error = Signal(str)           # an operation error: show it, never hide it

    def __init__(self, hub, text: str, provider: str = ""):
        super().__init__()
        self.hub, self.text, self.provider = hub, text, provider

    def run(self):
        generate = None
        if self.provider:
            generate = lambda prompt: generate_reply(self.provider, prompt)   # noqa: E731
        runtime = OperationsRuntime(self.hub.stack.engine, generate=generate)
        try:
            result = runtime.handle(self.text, employee_id=self.hub.service.employee_id())
        except ParseError as exc:
            self.failed.emit(str(exc))
            return
        except AIError as exc:
            self.error.emit(str(exc))
            return
        except Exception as exc:                    # noqa: BLE001 - shown, never silently run
            self.error.emit(str(exc))
            return
        self.planned.emit(result)


class AIReplyWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, provider: str, prompt: str):
        super().__init__()
        self.provider = provider
        self.prompt = prompt

    def run(self):
        try:
            self.succeeded.emit(generate_reply(self.provider, self.prompt))
        except AIError as exc:
            self.failed.emit(str(exc))


class ToolReplyWorker(QThread):
    """One chat turn in which the AI may use the tools that are turned on."""
    done = Signal(object)
    step = Signal(object)          # one tool result, shown while the AI works
    failed = Signal(str)

    def __init__(self, chat: ToolChat, text: str):
        super().__init__()
        self.chat, self.text = chat, text

    def run(self):
        try:
            self.done.emit(self.chat.send(self.text, on_step=self.step.emit))
        except Exception as exc:                    # noqa: BLE001 - shown in the chat
            self.failed.emit(str(exc))


class WorkflowBuildWorker(QThread):
    """Design one workflow in the background, so the chat can show each step."""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, assistant: "workflow_ai.WorkflowAssistant", text: str, links: dict):
        super().__init__()
        self.assistant, self.text, self.links = assistant, text, dict(links)

    def run(self):
        try:
            self.done.emit(self.assistant.send(self.text, **self.links))
        except AIError as exc:
            self.failed.emit(f"Request failed: {exc}")
        except Exception as exc:                    # noqa: BLE001 - shown in the chat
            self.failed.emit(str(exc))


class ActivityCard(QFrame):
    """The live list of what the AI is doing: reading, thinking, a step, the result.

    It is the same idea as a Claude answer that shows its work: every line appears above
    the finished answer, so the person can follow the work and stop trusting blindly.
    """

    def __init__(self):
        super().__init__()
        self.setObjectName("ActivityCard")
        self.setStyleSheet("QFrame#ActivityCard { border: 1px solid rgba(120,120,140,0.25); "
                           "border-radius: 10px; }")
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(IconLabel("sparkles", 14, "accent"))
        self.title = label("Working…", "h3")
        head.addWidget(self.title, 1)
        self.count = label("", "caption")
        head.addWidget(self.count)
        col.addLayout(head)
        self.lines = QVBoxLayout()
        self.lines.setSpacing(3)
        col.addLayout(self.lines)
        self._texts: list[str] = []

    def add(self, text: str) -> None:
        text = " ".join(str(text or "").split())
        if not text or text in self._texts:
            return
        self._texts.append(text)
        row = QHBoxLayout()
        row.setSpacing(6)
        dot = label("•", "caption")
        row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label(text, "caption", True), 1)
        self.lines.addLayout(row)
        self.count.setText(f"{len(self._texts)} step(s)")

    def finish(self, title: str = "Done") -> None:
        self.title.setText(title)


class Bubble(QFrame):
    def __init__(self, who: str, text: str | None = None, widget: QWidget | None = None):
        super().__init__()
        self.setObjectName("Bubble")
        self.setProperty("who", who)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 12, 15, 12)
        lay.setSpacing(10)
        if text:
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(lb)
        if widget:
            lay.addWidget(widget)
        self.setMaximumWidth(640)


def org_agents(workspace=None) -> list[dict]:
    """The project's agents, with the employee and the AI provider each one is linked to."""
    from ...agents.store import OrgStore
    if workspace is not None:
        path = workspace.folder("agents") / "agents.db"
    else:
        from .agents import default_store_path
        path = default_store_path()
    try:
        store = OrgStore(path)
        rows = store.list_agents()
    except Exception:                    # a project with no staff file yet
        return []
    out = []
    for row in rows:
        emp = store.get_employee(row.get("employee_id", "")) or {}
        manager = store.manager_of(emp) if emp else None
        out.append({"id": row.get("id", ""), "name": row.get("name", ""),
                    "position": emp.get("position") or row.get("role", ""),
                    "employee": emp.get("name", ""),
                    "employee_id": row.get("employee_id", ""),
                    "email": emp.get("email", ""),
                    "department": emp.get("department", ""),
                    "manager": (manager or {}).get("name", ""),
                    "ai_provider_id": row.get("ai_provider_id", "")})
    return out


def message_row(who: str, bubble: Bubble) -> QWidget:
    w = QWidget()
    r = QHBoxLayout(w)
    r.setContentsMargins(0, 0, 0, 0)
    r.setSpacing(10)
    if who == "user":
        r.addStretch()
        r.addWidget(bubble)
    else:
        av = Avatar("AI", 30)
        r.addWidget(av, 0, Qt.AlignmentFlag.AlignTop)
        r.addWidget(bubble)
        r.addStretch()
    return w


def plan_card() -> QWidget:
    w = QWidget()
    col = QVBoxLayout(w)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(6)
    for i, (key, title, sub) in enumerate(PLAN, 1):
        step = QFrame()
        step.setObjectName("PlanStep")
        r = QHBoxLayout(step)
        r.setContentsMargins(10, 8, 12, 8)
        r.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(node_pixmap(key, 28))
        ic.setFixedSize(28, 28)
        r.addWidget(ic)
        c = QVBoxLayout()
        c.setSpacing(0)
        c.addWidget(label(title, "h3"))
        c.addWidget(label(sub, "caption"))
        r.addLayout(c, 1)
        r.addWidget(Badge(f"Step {i}", "neutral"))
        col.addWidget(step)
    btns = QHBoxLayout()
    btns.setSpacing(8)
    btns.addWidget(IconButton("workflow", "Open in builder", "primary", 14))
    btns.addWidget(IconButton("wand", "Refine", "", 14))
    btns.addStretch()
    col.addSpacing(4)
    col.addLayout(btns)
    return w


def proposal_card(result: dict, on_open) -> QWidget:
    """A short, honest card for one prepared operation."""
    proposal = result.get("proposal") or {}
    status = result.get("status", "")
    host = QWidget()
    col = QVBoxLayout(host)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(6)
    tone = {"executed": "ok", "awaiting_native_authorization": "warn",
            "rejected": "err", "failed": "err"}.get(status, "info")
    titles = {
        "executed": "Operation ran and was verified",
        "awaiting_native_authorization": "Waiting for the system's authorization",
        "rejected": "Policy blocked this operation",
        "failed": "The operation failed",
    }
    row = QHBoxLayout()
    row.addWidget(label(titles.get(status, "Operation prepared"), "h3"), 1)
    row.addWidget(Badge(status.replace("_", " ").title(), tone))
    col.addLayout(row)
    col.addWidget(label(proposal.get("summary") or proposal.get("operation", ""), "muted", True))
    payload = json.dumps(proposal.get("payload") or {}, sort_keys=True)
    col.addWidget(label(f"Payload: {payload[:240]}", "caption", True))
    if status == "awaiting_native_authorization":
        col.addWidget(label(
            "The employee must sign in or approve inside the integrated system. "
            "OfficeMind does not decide this.", "caption", True))
    if proposal.get("verification"):
        col.addWidget(label("Verification passed." if proposal["verification"].get("verified")
                            else "Verification failed.", "caption"))
    button = IconButton("shield", "Open in Action Centre", "outline", 13)
    button.clicked.connect(lambda _=False: on_open(proposal.get("id", "")))
    col.addWidget(button)
    return host


class AssistantPage(QWidget):
    open_operations = Signal(str)          # a proposal id to show in the Action Centre
    flow_ready = Signal(object)            # an AI-made workflow to save and open in the builder
    agents_requested = Signal()            # the project has no agent yet: open AI Agents
    activity = Signal(str)                 # one live line of what the AI is doing

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        self._worker: AIReplyWorker | None = None
        self._plan_worker: OpsPlanWorker | None = None
        self._tool_worker: ToolReplyWorker | None = None
        self._wf_worker: WorkflowBuildWorker | None = None
        self._tool_chat: ToolChat | None = None
        self._toolbox = Toolbox(workspace)
        self._pending_text = ""
        self._workflow_mode = False
        self._flow_assistant: workflow_ai.WorkflowAssistant | None = None
        self._agent_rows: list[dict] = []
        self._answer_fields: list[tuple[str, QWidget]] = []
        self._ready_flow: dict | None = None
        self._pending_integrations: list[dict] = []
        self._activity_card: ActivityCard | None = None
        self.store = ChatStore(workspace)       # every chat is kept in the project
        self.chat_id = ""
        self.ops_hub = get_ops_hub()
        self.activity.connect(self._activity_line)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # --- history ------------------------------------------------------
        side = QFrame(objectName="SidePanel")
        side.setStyleSheet("QFrame#SidePanel { border-left: none; border-right: 1px solid transparent; }")
        side.setFixedWidth(max(240, min(320, theme.px(270))))
        self.history_panel = side
        sc = QVBoxLayout(side)
        sc.setContentsMargins(14, 16, 14, 14)
        sc.setSpacing(10)
        new_chat = IconButton("plus", "New chat", "primary", 14)
        new_chat.clicked.connect(self.new_chat)
        sc.addWidget(new_chat)

        # Skills: a long list of ready prompts, like the skill list of a chat app.
        sc.addWidget(label("SKILLS", "section"))
        self.skill_search = QLineEdit(placeholderText="Find a skill…")
        self.skill_search.setClearButtonEnabled(True)
        self.skill_search.textChanged.connect(self._fill_skills)
        sc.addWidget(self.skill_search)
        self.skill_list = QListWidget()
        self.skill_list.setMinimumHeight(170)
        self.skill_list.setMaximumHeight(260)
        self.skill_list.itemClicked.connect(self._skill_clicked)
        sc.addWidget(self.skill_list)
        self._fill_skills("")
        sc.addWidget(label("RECENT", "section"))
        hist = QListWidget()
        hist.setCurrentRow(-1)
        hist.itemClicked.connect(self._history_clicked)
        self.history = hist
        sc.addWidget(hist, 1)
        sc.addWidget(label("Your chats are saved in this project.", "caption", True))
        self._refresh_history()
        row.addWidget(side)

        # --- chat ---------------------------------------------------------
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(28, 16, 28, 12)
        self.chat_header = top
        top.addWidget(IconLabel("sparkles", 20, "accent"))
        self.chat_title = label("AI Assistant", "h2")
        top.addWidget(self.chat_title)
        self.chat_badge = Badge("Chat", "neutral")
        top.addWidget(self.chat_badge)
        top.addStretch()
        top.addWidget(IconButton("dots", "", "icon", 18))
        main.addLayout(top)
        main.addWidget(divider())

        self.msgs = QVBoxLayout()
        self.msgs.setSpacing(16)
        self.msgs.setContentsMargins(28, 22, 28, 22)
        inner = QWidget()
        inner.setLayout(self.msgs)
        self.scroll = scrolled(inner)
        main.addWidget(self.scroll, 1)

        self.msgs.addStretch()

        # --- composer -----------------------------------------------------
        dock = QWidget()
        dc = QVBoxLayout(dock)
        dc.setContentsMargins(28, 0, 28, 20)
        dc.setSpacing(10)
        self.composer_layout = dc

        # --- workflow mode: there is no agent picker. The AI reads the agent files
        # (agents, employees and who reports to whom) and chooses who runs the work.
        self.workflow_bar = QWidget()
        wb = QVBoxLayout(self.workflow_bar)
        wb.setContentsMargins(0, 0, 0, 0)
        wb.setSpacing(4)
        wb.addWidget(label("The AI reads your agents and employees, and picks who runs the "
                           "workflow. You do not choose one here.", "caption", True))
        self.workflow_note = label("", "caption", True)
        wb.addWidget(self.workflow_note)
        self.workflow_bar.hide()
        dc.addWidget(self.workflow_bar)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.suggestion_buttons = []
        for s in SUGGESTIONS[:3]:
            b = IconButton("", s, "chip")
            b.clicked.connect(lambda _=False, t=s: self.input.setText(t))
            self.suggestion_buttons.append(b)
            chips.addWidget(b)
        chips.addStretch()
        dc.addLayout(chips)
        box = Card(10, 6)
        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(IconButton("paperclip", "", "icon", 18, "Attach a file"))
        self.input = QLineEdit(objectName="Bare")
        self.input.setPlaceholderText("Describe what you want to automate…")
        self.input.returnPressed.connect(self.send)
        line.addWidget(self.input, 1)
        self.provider = QComboBox()
        self.refresh_providers()
        line.addWidget(self.provider)
        self.send_button = IconButton("send", "", "primary", 16, "Send")
        self.send_button.setFixedSize(38, 36)
        self.send_button.clicked.connect(self.send)
        line.addWidget(self.send_button)
        box.body.addLayout(line)
        dc.addWidget(box)
        self.tools_note = label("", "caption", True)
        dc.addWidget(self.tools_note)
        self._refresh_tools_note()
        main.addWidget(dock)

        wrap = QWidget()
        wrap.setLayout(main)
        row.addWidget(wrap, 1)

        self._greeting()

    def refresh_providers(self) -> None:
        """List the AI providers the person added under Integrations."""
        current = self.provider.currentData()
        self.provider.clear()
        choices = provider_choices()
        for name, pid in choices:
            self.provider.addItem(name, pid)
        if not choices:
            self.provider.addItem("No AI provider added", "")
        self.provider.setCurrentIndex(max(0, self.provider.findData(current)))

    def showEvent(self, event):
        self.refresh_providers()
        self._refresh_tools_note()
        super().showEvent(event)
        self._update_responsive_layout()

    def _refresh_tools_note(self) -> None:
        """Say which tools the AI may use, or that it has none."""
        on = [tool["name"] for tool in self._toolbox.enabled()]
        self.tools_note.setText(
            "The AI can use: " + ", ".join(on) + ". Change this under Connect → Tools."
            if on else "The AI cannot run commands or make files yet. Turn tools on under "
                       "Connect → Tools.")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        compact = self.width() < 900
        self.history_panel.setVisible(not compact)
        for button in self.suggestion_buttons:
            button.setVisible(not compact)
        margin = 14 if compact else 28
        self.chat_header.setContentsMargins(margin, 16, margin, 12)
        self.msgs.setContentsMargins(margin, 22, margin, 22)
        self.composer_layout.setContentsMargins(margin, 0, margin, 20)

    def _add(self, who: str, text: str):
        self.msgs.addWidget(message_row(who, Bubble(who, text)))

    # ------------------------------------------------------------ saved chats
    def _greeting(self) -> None:
        """The first words of an empty chat."""
        if self._workflow_mode:
            text = ("Describe the work in one sentence, for example “create a secretary workflow”. "
                    "I read the agent files, choose the agent and the approver myself, and show "
                    "every step here while I work. At the end I save the workflow and open it "
                    "on the canvas.")
        else:
            text = ("Ask me for office work, or say “create a secretary workflow”. I show what "
                    "I am doing while I work, and I bring the finished workflow to the canvas.")
        self._bubble("assistant", Bubble("assistant", text))

    def _remember(self, who: str, text: str, kind: str = "text") -> None:
        """Keep this turn in the saved chat (a chat is made on the first line)."""
        text = str(text or "").strip()
        if not text:
            return
        if not self.chat_id:
            self.chat_id = self.store.create(
                mode="workflow" if self._workflow_mode else "chat")["id"]
        self.store.append(self.chat_id, who, text, kind)
        self._refresh_history()

    # ------------------------------------------------------------ skills
    def _fill_skills(self, text: str = "") -> None:
        """List the skills that match the search, with a heading for each group."""
        self.skill_list.clear()
        found = skills.search(text)
        if not found:
            self.skill_list.addItem("No skill matches that word.")
            return
        groups: dict[str, list] = {}
        for skill in found:
            groups.setdefault(skill.group, []).append(skill)
        for group in skills.GROUPS:
            items = groups.get(group)
            if not items:
                continue
            head = QListWidgetItem(group.upper())
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            self.skill_list.addItem(head)
            for skill in items:
                item = QListWidgetItem(f"{skill.name} — {skill.hint}")
                item.setData(Qt.ItemDataRole.UserRole, skill.key)
                item.setToolTip(skill.prompt)
                self.skill_list.addItem(item)

    def _skill_clicked(self, item) -> None:
        """Put the prompt of the chosen skill in the composer."""
        key = item.data(Qt.ItemDataRole.UserRole)
        prompt = skills.prompt_for(key)
        if not prompt:
            return
        self.input.setText(prompt)
        self.input.setFocus()
        skill = skills.get(key)
        self.chat_badge.setText(f"Skill: {skill.name}" if skill else "Chat")

    def _refresh_history(self) -> None:
        """The saved chats in the left list, newest first."""
        self.history.blockSignals(True)
        self.history.clear()
        for chat in self.store.list():
            item = QListWidgetItem(chat.get("title") or "New chat")
            item.setData(Qt.ItemDataRole.UserRole, chat.get("id", ""))
            item.setToolTip(chat.get("updated", ""))
            self.history.addItem(item)
            if chat.get("id") == self.chat_id:
                self.history.setCurrentItem(item)
        self.history.blockSignals(False)

    def _history_clicked(self, item) -> None:
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        if chat_id and chat_id != self.chat_id:
            self._open_chat(chat_id)

    def _open_chat(self, chat_id: str) -> None:
        """Show a saved chat again."""
        chat = self.store.get(chat_id)
        if chat is None:
            return
        self.chat_id = chat_id
        self._clear_messages()
        self._reset_for_chat(chat.get("mode", "chat"))
        messages = chat.get("messages") or []
        for message in messages:
            self._add(message.get("who", "assistant"), message.get("text", ""))
        if not messages:
            self._greeting()
        self._refresh_history()

    def _reset_for_chat(self, mode: str) -> None:
        """Put the page in chat or workflow mode, with nothing half done."""
        self._workflow_mode = mode == "workflow"
        self._flow_assistant = None
        self._answer_fields = []
        self._ready_flow = None
        self._pending_integrations = []
        self._tool_chat = None
        self._activity_card = None
        self.workflow_bar.setVisible(self._workflow_mode)
        self.chat_title.setText("Build a workflow" if self._workflow_mode else "AI Assistant")
        self.chat_badge.setText("Workflow" if self._workflow_mode else "Chat")
        self.input.setPlaceholderText("Describe what the workflow should do…"
                                      if self._workflow_mode
                                      else "Describe what you want to automate…")
        if self._workflow_mode:
            self._refresh_agents()

    # ------------------------------------------------------------ what the AI is doing
    def _set_activity(self, card: "ActivityCard | None") -> None:
        self._activity_card = card

    def _activity_line(self, text: str) -> None:
        """One line of the live trace (runs in the window thread)."""
        if self._activity_card is None:
            return
        self._activity_card.add(text)
        QTimer.singleShot(30, self._to_bottom)

    def _finish_activity(self, title: str = "Done") -> None:
        if self._activity_card is not None:
            self._activity_card.finish(title)
            self._activity_card = None

    # ------------------------------------------------------------ workflow mode
    def new_chat(self):
        """Start a fresh conversation; the saved chats stay in the list."""
        self._clear_messages()
        self.chat_id = ""
        self._reset_for_chat("chat")
        self._greeting()

    def start_workflow_build(self):
        """The builder's Build with AI button brings the person to this tab."""
        self.refresh_providers()
        self._clear_messages()
        self.chat_id = ""
        self._reset_for_chat("workflow")
        self._greeting()
        if not self.provider.currentData():
            self._bubble("assistant", Bubble(
                "assistant",
                "No AI provider is set up yet. Add one under Integrations → AI provider, "
                "then describe the workflow here."))

    def _clear_messages(self):
        while self.msgs.count():
            item = self.msgs.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.msgs.addStretch()

    def _bubble(self, who: str, bubble: Bubble) -> None:
        self.msgs.insertWidget(self.msgs.count() - 1, message_row(who, bubble))
        QTimer.singleShot(80, self._to_bottom)

    def _refresh_agents(self) -> None:
        """Read the agent files: which agents exist, and the employee each one works for."""
        self._agent_rows = org_agents(self.workspace)
        if self._agent_rows:
            names = ", ".join(
                (agent["name"] or "Agent")
                + (f" for {agent['employee']}" if agent.get("employee") else "")
                for agent in self._agent_rows)
            self.workflow_note.setText("Agents I can read: " + names + ".")
        else:
            self.workflow_note.setText(
                "This project has no agent yet. Add an agent and map it to an employee first.")


    def _agent_links(self) -> dict:
        """Who runs the flow is the AI's choice, so no agent is sent from here."""
        return {"organisation_id": self.workspace.id if self.workspace else ""}

    def _mail_problems(self) -> list[str]:
        if self.workspace is None:
            return []
        try:
            return channels.load_from_workspace(self.workspace).mail_problems()
        except Exception:                    # a project with no channels file yet
            return []

    def _workflow_assistant(self) -> workflow_ai.WorkflowAssistant:
        if self._flow_assistant is None:
            try:
                integrations = [{"name": r.get("name", ""), "type": r.get("type", "")}
                                for r in get_hub().custom_items()]
            except Exception:
                integrations = []
            self._flow_assistant = workflow_ai.WorkflowAssistant(
                self.provider.currentData() or "", agents=self._agent_rows,
                integrations=integrations, mail_problems=self._mail_problems(),
                on_event=self.activity.emit)
        return self._flow_assistant

    def _workflow_busy(self, on: bool) -> None:
        self.input.setEnabled(not on)
        self.send_button.set_loading(on)
        self.provider.setEnabled(not on)
        if on:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()

    def _workflow_send(self, text: str) -> None:
        """Plan the workflow in the background and show each step as it happens."""
        if self._wf_worker is not None and self._wf_worker.isRunning():
            return
        self._bubble("user", Bubble("user", text))
        self._remember("user", text)
        self.input.clear()
        card = ActivityCard()
        self._set_activity(card)
        self._bubble("assistant", Bubble("assistant", widget=card))
        self._activity_line("Your words: " + text)
        try:
            assistant = self._workflow_assistant()
        except (AIError, OSError) as exc:
            self._activity_line(str(exc))
            self._finish_activity("Stopped")
            self._bubble("assistant", Bubble("assistant", f"Request failed: {exc}"))
            return
        self._workflow_busy(True)
        worker = WorkflowBuildWorker(assistant, text, self._agent_links())
        self._wf_worker = worker
        worker.done.connect(self._workflow_done)
        worker.failed.connect(self._workflow_failed)
        worker.finished.connect(self._workflow_finished)
        worker.start()

    def _workflow_done(self, result: dict) -> None:
        self._workflow_busy(False)
        self._render_workflow(result)

    def _workflow_failed(self, message: str) -> None:
        self._workflow_busy(False)
        self._activity_line(message)
        self._finish_activity("Stopped")
        self._bubble("assistant", Bubble("assistant", message))
        self._remember("assistant", message)

    def _workflow_finished(self) -> None:
        self._wf_worker = None

    def wait_for_workflow(self, timeout_ms: int = 20000) -> None:
        """Block until the running build finishes; for tests and scripts."""
        worker = self._wf_worker
        if worker is not None and worker.isRunning():
            worker.wait(timeout_ms)
        QApplication.processEvents()

    @staticmethod
    def _field_value(widget: QWidget) -> str:
        if isinstance(widget, QComboBox):
            return str(widget.currentData() or widget.currentText() or "").strip()
        return str(widget.text() if hasattr(widget, "text") else "").strip()

    @staticmethod
    def _flow_words(flow: dict) -> str:
        """The line that is saved in the chat for a finished workflow."""
        steps = ", ".join(str(node.get("name") or node.get("type")) for node in flow["nodes"])
        return f"Workflow ready: {len(flow['nodes'])} steps ({steps}). Opened on the canvas."

    def _render_workflow(self, result: dict) -> None:
        bubble = Bubble("assistant")
        col = bubble.layout()
        flow = result.get("flow")
        if flow:
            self._ready_flow = flow
            self._pending_integrations = result.get("integrations") or []
            self._activity_line(f"Workflow ready: {len(flow['nodes'])} steps, "
                                f"{len(flow['edges'])} links.")
            steps = "\n".join(f"{i}. {n['name']}  ({n['type']})"
                              for i, n in enumerate(flow["nodes"], start=1))
            col.addWidget(label("Your workflow is ready.", "h3"))
            col.addWidget(label(f"{len(flow['nodes'])} steps, {len(flow['edges'])} connections. "
                                "Open it in the builder to change anything.", "muted", True))
            col.addWidget(label(steps, "caption"))
            if self._pending_integrations:
                names = ", ".join(i.get("name", "") for i in self._pending_integrations)
                col.addWidget(label(
                    "These systems are not in the project yet: " + names + ". Approve them "
                    "and the app adds each one on the Integrations page, then opens the "
                    "workflow so you can fill any endpoint.", "muted", True))
                approve = IconButton(
                    "check", f"Approve and create {len(self._pending_integrations)} integration(s)",
                    "primary", 14, "Add the missing integrations and open the workflow")
                approve.clicked.connect(self._approve_integrations)
                col.addWidget(approve, 0, Qt.AlignmentFlag.AlignLeft)
            open_button = IconButton("workflow", "Open in builder", "outline", 14,
                                     "Save the workflow and show it on the canvas")
            open_button.clicked.connect(self._open_ready_flow)
            col.addWidget(open_button, 0, Qt.AlignmentFlag.AlignLeft)
            self._bubble("assistant", bubble)
            self._remember("assistant", self._flow_words(flow))
            self._finish_activity("Done")
            if not self._pending_integrations:
                # Nothing else to approve: save the .flow and show the canvas at once.
                QTimer.singleShot(700, self._open_ready_flow)
            return

        notes = result.get("notes") or ""
        if notes:
            col.addWidget(label(notes, "muted", True))
        questions = result.get("questions") or []
        for question in questions:
            if question.get("blocked"):
                col.addWidget(label(question["question"], "error", True))
        answerable = [q for q in questions if not q.get("blocked")]
        self._answer_fields = []
        if answerable:
            col.addWidget(label("Answer these so the workflow is right", "h3"))
            for question in answerable:
                col.addWidget(label(question["question"], "muted", True))
                choices = [c for c in (question.get("choices") or []) if c.get("value")]
                if question.get("kind") == "choice" and choices:
                    field = QComboBox()
                    for choice in choices:
                        field.addItem(str(choice.get("label") or choice["value"]), choice["value"])
                else:
                    field = QLineEdit()
                    field.setPlaceholderText("Your answer")
                col.addWidget(field)
                self._answer_fields.append((question["key"], field))
            answers_button = IconButton("check", "Send answers", "outline", 14)
            answers_button.clicked.connect(self._send_workflow_answers)
            col.addWidget(answers_button, 0, Qt.AlignmentFlag.AlignLeft)
            self._answer_fields[0][1].setFocus()
        if any(q.get("needs_agent") for q in questions):
            agents_button = IconButton("users", "Open AI Agents", "outline", 14,
                                       "Add the agent that runs this workflow")
            agents_button.clicked.connect(self.agents_requested.emit)
            col.addWidget(agents_button, 0, Qt.AlignmentFlag.AlignLeft)
        if not questions and not notes:
            col.addWidget(label("The AI did not return a workflow. Describe it again, please.",
                                "muted", True))
        self._bubble("assistant", bubble)
        said = "\n".join([notes] + [q["question"] for q in questions]).strip()
        self._remember("assistant", said or "The AI did not return a workflow.")
        self._finish_activity("Needs one thing" if any(q.get("blocked") for q in questions)
                              else "Done")

    def _open_ready_flow(self) -> None:
        flow = self._ready_flow
        if flow:
            # Opening twice would save a second copy (name-2.flow), so the button is used once.
            self._ready_flow = None
            self._pending_integrations = []
            self.flow_ready.emit(flow)

    def _approve_integrations(self) -> None:
        """Add the integrations the AI asked for, then open the workflow on the canvas."""
        hub = get_hub()
        added, failed = [], []
        existing = {r.get("name", "").strip().lower() for r in hub.custom_items()}
        for item in getattr(self, "_pending_integrations", []):
            name = str(item.get("name") or "").strip()
            if not name or name.lower() in existing:
                continue
            url = str(item.get("url") or "").strip()
            try:
                hub.add_custom(name, "Custom", item.get("why") or
                               "Added by the AI workflow builder. Fill the endpoint on the canvas.",
                               {"url": url, "method": "POST" if url else "GET"})
                existing.add(name.lower())
                added.append(name)
            except Exception as exc:              # noqa: BLE001 - shown to the person
                failed.append(f"{name}: {exc}")
        self._pending_integrations = []
        note = ("Added: " + ", ".join(added) + ".") if added else ""
        if failed:
            note += " Not added: " + "; ".join(failed)
        if note:
            self._bubble("assistant", Bubble("assistant", note))
        self._open_ready_flow()

    def _send_workflow_answers(self) -> None:
        answers = {key: self._field_value(widget) for key, widget in self._answer_fields}
        answers = {key: value for key, value in answers.items() if value}
        if not answers:
            self._bubble("assistant", Bubble(
                "assistant", "Fix the red points first, then ask again."))
            return
        self._workflow_busy(True)
        try:
            result = self._flow_assistant.answer(answers, **self._agent_links())
        except (AIError, workflow_ai.WorkflowAIError, OSError) as exc:
            self._workflow_busy(False)
            self._bubble("assistant", Bubble("assistant", f"Request failed: {exc}"))
            return
        self._workflow_busy(False)
        self._render_workflow(result)

    def send(self):
        text = self.input.text().strip()
        if not text or (self._worker and self._worker.isRunning()) \
                or (self._plan_worker and self._plan_worker.isRunning()) \
                or (self._tool_worker and self._tool_worker.isRunning()) \
                or (self._wf_worker and self._wf_worker.isRunning()):
            return
        if self._workflow_mode:
            self._workflow_send(text)
            return
        if workflow_ai.looks_like_workflow(text):
            # "Create a secretary workflow" is a .flow file, not a Word document.
            # Build it here, so it lands in Workflows and opens on the canvas.
            self.start_workflow_build()
            self._workflow_send(text)
            return
        self.input.clear()
        self._bubble("user", Bubble("user", text))
        self._remember("user", text)
        self._pending_text = text
        if self.ops_hub.stack.registry.list():
            self._start_plan(text)
        else:
            self._start_chat(text)
        QTimer.singleShot(80, self._to_bottom)

    # -- operations path
    def _start_plan(self, text: str) -> None:
        provider = self.provider.currentData() or ""
        self._plan_worker = OpsPlanWorker(self.ops_hub, text, provider)
        self._plan_worker.planned.connect(self._ops_planned)
        self._plan_worker.failed.connect(self._ops_failed)
        self._plan_worker.error.connect(self._reply_error)
        self._plan_worker.finished.connect(self._plan_finished)
        self.input.setEnabled(False)
        self.send_button.set_loading(True)
        self.provider.setEnabled(False)
        self._plan_worker.start()

    def _ops_planned(self, result: dict) -> None:
        self.ops_hub.notify()
        bubble = Bubble("assistant")
        bubble.layout().addWidget(label(
            result.get("message") or "The operation was prepared.", "muted", True))
        bubble.layout().addWidget(proposal_card(result, self.open_operations.emit))
        self.msgs.insertWidget(self.msgs.count() - 1, message_row("assistant", bubble))
        self._remember("assistant", result.get("message") or "The operation was prepared.")
        QTimer.singleShot(80, self._to_bottom)

    def _ops_failed(self, message: str) -> None:
        # This was not a clear operation. Answer it as normal chat instead.
        self._fallback_text = self._pending_text or message

    def _plan_finished(self) -> None:
        self._plan_worker = None
        fallback = getattr(self, "_fallback_text", "")
        self._fallback_text = ""
        if fallback:
            self._start_chat(fallback)
            return
        self.input.setEnabled(True)
        self.send_button.set_loading(False)
        self.provider.setEnabled(True)

    # -- chat path
    def _start_chat(self, text: str) -> None:
        provider = self.provider.currentData() or ""
        # Show the work while it happens, the way a Claude answer shows its steps.
        card = ActivityCard()
        self._set_activity(card)
        self._bubble("assistant", Bubble("assistant", widget=card))
        self._activity_line("Thinking: reading your words.")
        if self._toolbox.enabled_keys():
            # Someone turned tools on: the AI answers and may use them.
            if self._tool_chat is None:
                self._tool_chat = ToolChat(provider, self._toolbox)
            self._tool_chat.provider_id = provider
            self._tool_worker = ToolReplyWorker(self._tool_chat, text)
            self._tool_worker.step.connect(self._tool_step)
            self._tool_worker.done.connect(self._tool_reply)
            self._tool_worker.failed.connect(self._reply_error)
            self._tool_worker.finished.connect(self._worker_finished)
            self.input.setEnabled(False)
            self.send_button.set_loading(True)
            self.provider.setEnabled(False)
            self._tool_worker.start()
            QTimer.singleShot(80, self._to_bottom)
            return
        self._worker = AIReplyWorker(provider, text)
        self._worker.succeeded.connect(self._reply)
        self._worker.failed.connect(self._reply_error)
        self._worker.finished.connect(self._worker_finished)
        self.input.setEnabled(False)
        self.send_button.set_loading(True)
        self.provider.setEnabled(False)
        self._worker.start()
        QTimer.singleShot(80, self._to_bottom)

    def _tool_step(self, step: dict) -> None:
        """One tool the AI used, shown live: the command, the file, or the failure."""
        if self._tool_chat is None:
            return
        self._activity_line(self._tool_chat.actions_text([step]) or "A tool ran.")

    def _reply(self, text: str):
        self._finish_activity("Done")
        self._bubble("assistant", Bubble("assistant", text))
        self._remember("assistant", text)

    def _tool_reply(self, result: dict):
        """The answer, plus a short line for each file or command the AI used."""
        self._finish_activity("Done")
        bubble = Bubble("assistant")
        bubble.layout().addWidget(label(
            result.get("reply") or "The AI did not send an answer.", "", True))
        actions = self._tool_chat.actions_text(result.get("steps") or []) if self._tool_chat else ""
        if actions:
            bubble.layout().addWidget(label(actions, "caption", True))
        self._bubble("assistant", bubble)
        self._remember("assistant", "\n".join(
            [result.get("reply") or ""] + ([actions] if actions else [])).strip())
        self._refresh_tools_note()

    def _reply_error(self, message: str):
        self._finish_activity("Stopped")
        text = f"Request failed: {message}"
        self._bubble("assistant", Bubble("assistant", text))
        self._remember("assistant", text)

    def _worker_finished(self):
        self.input.setEnabled(True)
        self.send_button.set_loading(False)
        self.provider.setEnabled(True)
        self._worker = None
        self._tool_worker = None

    def _to_bottom(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
