"""Approvals inbox: pending / approved / rejected cards with actions."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..icons import node_pixmap
from ...data.integrations import CATALOG
from ...data.sample import APPROVALS
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, IconLabel, PageHeader, label, scrolled


class ApprovalCard(Card):
    def __init__(self, data, on_change):
        super().__init__(18, 12)
        self.data, self.state, self.on_change = data, "Pending", on_change
        _id, title, who, wf, amount, src, due, note = data
        top = QHBoxLayout()
        top.setSpacing(14)
        ic = QLabel()
        ic.setPixmap(node_pixmap(src, 40))
        ic.setFixedSize(40, 40)
        top.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        c = QVBoxLayout()
        c.setSpacing(3)
        c.addWidget(label(title, "h2"))
        c.addWidget(label(f"{_id} · requested by {who} · from {wf}", "caption"))
        top.addLayout(c, 1)
        top.addWidget(Badge(due, "warn"), 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        info = QHBoxLayout()
        info.setSpacing(10)
        info.addWidget(Badge(amount, "neutral"))
        info.addWidget(Badge(CATALOG[src].name, "info"))
        info.addStretch()
        self.body.addLayout(info)

        ai = QHBoxLayout()
        ai.setSpacing(8)
        ai.addWidget(IconLabel("sparkles", 16, "accent"), 0, Qt.AlignmentFlag.AlignTop)
        ai.addWidget(label(note, "muted", True), 1)
        self.body.addLayout(ai)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        self.approve = IconButton("tick", "Approve", "success", 14)
        self.reject = IconButton("x", "Reject", "danger", 14)
        self.approve.clicked.connect(lambda: self.set_state("Approved"))
        self.reject.clicked.connect(lambda: self.set_state("Rejected"))
        self.actions.addWidget(self.approve)
        self.actions.addWidget(self.reject)
        self.actions.addWidget(IconButton("", "View details", "ghost"))
        self.actions.addStretch()
        self.result = Badge("", "ok")
        self.result.hide()
        self.actions.addWidget(self.result)
        self.body.addLayout(self.actions)

    def set_state(self, state: str):
        self.state = state
        pending = state == "Pending"
        self.approve.setVisible(pending)
        self.reject.setVisible(pending)
        self.result.setVisible(not pending)
        if not pending:
            self.result.set_tone("ok" if state == "Approved" else "err", state)
        self.on_change()


class ApprovalsPage(QWidget):
    def __init__(self):
        super().__init__()
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(16)
        self.head = PageHeader("Approvals", "")
        col.addWidget(self.head)
        self.chips = Chips(["Pending", "Approved", "Rejected"], "Pending")
        self.chips.changed.connect(lambda _: self._apply())
        row = QHBoxLayout()
        row.addWidget(self.chips)
        row.addStretch()
        col.addLayout(row)
        self.cards = [ApprovalCard(a, self._apply) for a in APPROVALS]
        for c in self.cards:
            col.addWidget(c)
        col.addStretch()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))
        self._apply()

    def _apply(self):
        cur = self.chips.current()
        for c in self.cards:
            c.setVisible(c.state == cur)
        pending = sum(1 for c in self.cards if c.state == "Pending")
        self.head.sub_label.setText(f"{pending} waiting for you · decisions are logged and sent back to the workflow")
        self.head.sub_label.setVisible(True)
