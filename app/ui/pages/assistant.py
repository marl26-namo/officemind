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
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QVBoxLayout, QWidget,
)

from ...ops import OperationsRuntime
from ...ops import ParseError
from ...services.ai import AIError, generate_reply, provider_choices
from ..icons import node_pixmap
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

    def __init__(self):
        super().__init__()
        self._worker: AIReplyWorker | None = None
        self._plan_worker: OpsPlanWorker | None = None
        self._pending_text = ""
        self.ops_hub = get_ops_hub()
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
        sc.addWidget(IconButton("plus", "New chat", "primary", 14))
        sc.addWidget(label("RECENT", "section"))
        hist = QListWidget()
        hist.setCurrentRow(-1)
        sc.addWidget(hist, 1)
        row.addWidget(side)

        # --- chat ---------------------------------------------------------
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(28, 16, 28, 12)
        self.chat_header = top
        top.addWidget(IconLabel("sparkles", 20, "accent"))
        top.addWidget(label("Invoice approval flow", "h2"))
        top.addWidget(Badge("Draft", "neutral"))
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

        self._add("user", "When an invoice arrives in Gmail, extract the fields and ask my finance manager "
                          "to approve anything over 5,000. Then create the bill in QuickBooks.")
        self.msgs.addWidget(message_row("assistant", Bubble(
            "assistant",
            "Here's the workflow I'd build. It watches Gmail, reads each invoice with AI, "
            "routes large amounts to Teams for approval, and files the bill automatically.",
            plan_card())))
        self.msgs.addStretch()

        # --- composer -----------------------------------------------------
        dock = QWidget()
        dc = QVBoxLayout(dock)
        dc.setContentsMargins(28, 0, 28, 20)
        dc.setSpacing(10)
        self.composer_layout = dc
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
        main.addWidget(dock)

        wrap = QWidget()
        wrap.setLayout(main)
        row.addWidget(wrap, 1)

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
        super().showEvent(event)
        self._update_responsive_layout()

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

    def send(self):
        text = self.input.text().strip()
        if not text or (self._worker and self._worker.isRunning()) \
                or (self._plan_worker and self._plan_worker.isRunning()):
            return
        self.input.clear()
        self.msgs.insertWidget(self.msgs.count() - 1, message_row("user", Bubble("user", text)))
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
        self._worker = AIReplyWorker(provider, text)
        self._worker.succeeded.connect(self._reply)
        self._worker.failed.connect(self._reply_error)
        self._worker.finished.connect(self._worker_finished)
        self.input.setEnabled(False)
        self.send_button.set_loading(True)
        self.provider.setEnabled(False)
        self._worker.start()
        QTimer.singleShot(80, self._to_bottom)

    def _reply(self, text: str):
        self.msgs.insertWidget(self.msgs.count() - 1, message_row("assistant", Bubble("assistant", text)))
        QTimer.singleShot(80, self._to_bottom)

    def _reply_error(self, message: str):
        self.msgs.insertWidget(self.msgs.count() - 1, message_row("assistant", Bubble(
            "assistant", f"Request failed: {message}")))
        QTimer.singleShot(80, self._to_bottom)

    def _worker_finished(self):
        self.input.setEnabled(True)
        self.send_button.set_loading(False)
        self.provider.setEnabled(True)
        self._worker = None

    def _to_bottom(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
