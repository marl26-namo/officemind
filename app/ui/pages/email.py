"""Email management: folders, AI-tagged message list, reader with summary + replies."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from ...data.sample import EMAILS
from ..theme import theme
from ..widgets import (
    Avatar, Badge, Card, IconButton, IconLabel, divider, label, scrolled,
)

BODIES = {
    0: ("Hi team,\n\nPlease find attached invoice INV-20418 for the November deliveries (14 pallets, "
        "3 routes). Payment terms are 30 days from the invoice date.\n\nKind regards,\nNorthwind Logistics",
        "Invoice from Northwind Logistics for $48,200, due in 30 days. Amount is above your auto-approve limit.",
        ["Approve and file", "Ask for PO number", "Forward to finance"]),
    1: ("Hello,\n\nAttached is the renewal agreement for the 3rd floor offices. Please review clause 7 "
        "(rent escalation) and sign by Friday.\n\nBest,\nLakeview Offices",
        "Lease renewal with a 6% rent increase. One clause (7.2) differs from the previous term.",
        ["Send for e-signature", "Request changes", "Remind me Thursday"]),
}
DEFAULT_BODY = ("Hello,\n\nThis is a demo message body. In the real app the full email content "
                "appears here with attachments and thread history.\n\nThanks.",
                "Short AI summary of the message appears here, with detected dates, amounts and actions.",
                ["Reply with AI", "Create rule", "Snooze"])


class MailRow(QWidget):
    def __init__(self, sender, subject, preview, time, tag, tone, unread):
        super().__init__()
        self.setFixedHeight(theme.px(84, 72))
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)
        row.addWidget(Avatar(sender[0], 34), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(label(sender, "h3"))
        top.addStretch()
        top.addWidget(label(time, "caption"))
        col.addLayout(top)
        sub = label(subject, "muted")
        sub.setMaximumWidth(280)
        col.addWidget(sub)
        bot = QHBoxLayout()
        bot.setSpacing(6)
        pv = label(preview[:44] + "…", "caption")
        bot.addWidget(pv)
        bot.addStretch()
        bot.addWidget(Badge(tag, tone))
        col.addLayout(bot)
        row.addLayout(col, 1)


class EmailPage(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # folders
        folders = QFrame(objectName="SidePanel")
        folders.setStyleSheet("QFrame#SidePanel { border-left: none; }")
        folders.setFixedWidth(220)
        self.folders = folders
        fc = QVBoxLayout(folders)
        fc.setContentsMargins(14, 16, 14, 14)
        fc.setSpacing(6)
        fc.addWidget(IconButton("pen", "Compose", "primary", 14))
        fc.addSpacing(6)
        fl = QListWidget()
        for t in ["Inbox  ·  12", "AI triaged  ·  8", "Needs reply  ·  3", "Automated  ·  41", "Sent", "Archive"]:
            fl.addItem(t)
        fl.setCurrentRow(0)
        fc.addWidget(fl, 1)
        row.addWidget(folders)

        # list
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 16, 14, 12)
        head.addWidget(label("Inbox", "h2"))
        head.addWidget(Badge("AI sorted", "accent"))
        head.addStretch()
        head.addWidget(IconButton("filter", "", "icon", 16, "Filter"))
        mid.addLayout(head)
        mid.addWidget(divider())
        self.list = QListWidget(objectName="MailList")
        for e in EMAILS:
            it = QListWidgetItem()
            it.setSizeHint(QSize(0, theme.px(88, 76)))
            self.list.addItem(it)
            self.list.setItemWidget(it, MailRow(*e))
        self.list.currentRowChanged.connect(self._show)
        mid.addWidget(self.list, 1)
        wrap = QWidget()
        wrap.setLayout(mid)
        wrap.setMinimumWidth(240)
        wrap.setMaximumWidth(400)
        self.message_list = wrap
        row.addWidget(wrap)
        row.addWidget(divider(True))

        # reader
        inner = QWidget()
        rc = QVBoxLayout(inner)
        rc.setContentsMargins(32, 24, 32, 24)
        rc.setSpacing(16)
        self.subject = label("", "title")
        self.subject.setWordWrap(True)
        rc.addWidget(self.subject)
        meta = QHBoxLayout()
        self.avatar_slot = QHBoxLayout()
        meta.addLayout(self.avatar_slot)
        self.sender = label("", "h3")
        self.when = label("", "caption")
        mc = QVBoxLayout()
        mc.setSpacing(0)
        mc.addWidget(self.sender)
        mc.addWidget(self.when)
        meta.addLayout(mc, 1)
        meta.addWidget(IconButton("reply", "Reply", "", 14))
        meta.addWidget(IconButton("archive", "", "icon", 18, "Archive"))
        rc.addLayout(meta)

        summary = QFrame(objectName="Callout")
        sl = QVBoxLayout(summary)
        sl.setContentsMargins(16, 14, 16, 14)
        sl.setSpacing(6)
        h = QHBoxLayout()
        h.setSpacing(8)
        h.addWidget(IconLabel("sparkles", 16, "accent"))
        h.addWidget(label("AI summary", "h3"))
        h.addStretch()
        sl.addLayout(h)
        self.summary = label("", "muted", True)
        sl.addWidget(self.summary)
        rc.addWidget(summary)

        self.body = label("", None, True)
        rc.addWidget(self.body)
        rc.addWidget(label("SUGGESTED REPLIES", "section"))
        self.replies = QHBoxLayout()
        self.replies.setSpacing(8)
        rc.addLayout(self.replies)
        rc.addStretch()
        auto = Card(14, 6)
        ar = QHBoxLayout()
        ar.addWidget(IconLabel("workflow", 18, "accent"))
        ar.addWidget(label("Automate emails like this one", "h3"))
        ar.addStretch()
        ar.addWidget(IconButton("plus", "Create rule", "", 14))
        auto.body.addLayout(ar)
        rc.addWidget(auto)
        row.addWidget(scrolled(inner), 1)

        self.list.setCurrentRow(0)

    def refresh_theme(self):
        """Keep list rows tall enough when the text size changes."""
        height = theme.px(88, 76)
        for index in range(self.list.count()):
            item = self.list.item(index)
            item.setSizeHint(QSize(0, height))
            row = self.list.itemWidget(item)
            if row is not None:
                row.setFixedHeight(theme.px(84, 72))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        show_folders = self.width() >= 1000
        self.folders.setVisible(show_folders)
        available = self.width() - (220 if show_folders else 0)
        self.message_list.setFixedWidth(
            max(theme.px(240, 220), min(theme.px(400, 340), int(available * 0.4))))
        margins = 16 if self.width() < 1000 else 32
        self.body.parentWidget().layout().setContentsMargins(
            margins, 24, margins, 24)

    def _show(self, i: int):
        if i < 0:
            return
        sender, subject, _pv, time, _tag, _tone, _u = EMAILS[i]
        body, summary, replies = BODIES.get(i, DEFAULT_BODY)
        self.subject.setText(subject)
        self.sender.setText(sender)
        self.when.setText(f"Today, {time}  ·  to me")
        self.body.setText(body.replace("\n", "<br>"))
        self.summary.setText(summary)
        while self.avatar_slot.count():
            w = self.avatar_slot.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.avatar_slot.addWidget(Avatar(sender[0], 38))
        while self.replies.count():
            w = self.replies.takeAt(0).widget()
            if w:
                w.deleteLater()
        for r in replies:
            self.replies.addWidget(IconButton("", r, "chip"))
        self.replies.addStretch()
