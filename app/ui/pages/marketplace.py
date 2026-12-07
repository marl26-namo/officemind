"""Integrations marketplace: searchable, filterable grid of app cards."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QVBoxLayout, QWidget,
)

from ..icons import node_pixmap
from ...data.integrations import CATALOG, CATEGORIES
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, PageHeader, label, scrolled


class IntegrationCard(Card):
    def __init__(self, it):
        super().__init__(16, 10)
        self.it = it
        self.connected = it.connected
        self.setMinimumHeight(176)
        top = QHBoxLayout()
        top.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(node_pixmap(it.key, 44))
        ic.setFixedSize(44, 44)
        top.addWidget(ic)
        c = QVBoxLayout()
        c.setSpacing(1)
        c.addWidget(label(it.name, "h2"))
        c.addWidget(label(it.category, "caption"))
        top.addLayout(c, 1)
        self.badge = Badge("Connected", "ok")
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)
        self.body.addWidget(label(it.desc, "muted", True))
        self.body.addStretch()
        self.btn = IconButton("", "", "")
        self.btn.clicked.connect(self._toggle)
        self.body.addWidget(self.btn)
        self._sync()

    def _toggle(self):
        self.connected = not self.connected
        self._sync()

    def _sync(self):
        self.badge.setVisible(self.connected)
        self.btn.icon_name = "tick" if self.connected else "plus"
        self.btn.setText("Manage" if self.connected else "Connect")
        self.btn.refresh_theme()


class MarketplacePage(QWidget):
    def __init__(self):
        super().__init__()
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(18)
        head = PageHeader("Integrations",
                          "Connect Microsoft Office, Google Workspace, Adobe, messaging, accounting, banking and government systems.")
        col.addWidget(head)

        bar = QHBoxLayout()
        self.filter_bar = bar
        bar.setSpacing(12)
        self.search = QLineEdit(placeholderText="Search integrations…")
        self.search.setMinimumWidth(180)
        self.search.setMaximumWidth(300)
        self.search.textChanged.connect(self._apply)
        bar.addWidget(self.search)
        self.chips = Chips(["All"] + [c for c in CATEGORIES if c != "Core"], "All")
        self.chips.changed.connect(lambda _: self._apply())
        self.chip_scroll = QScrollArea()
        self.chip_scroll.setWidgetResizable(False)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chips.setFixedSize(self.chips.sizeHint())
        self.chip_scroll.setWidget(self.chips)
        self.chip_scroll.setFixedHeight(self.chips.sizeHint().height() + 4)
        bar.addWidget(self.chip_scroll, 1)
        bar.addStretch()
        col.addLayout(bar)

        self.grid = QGridLayout()
        self.grid.setSpacing(16)
        col.addLayout(self.grid)
        col.addStretch()

        self.cards = [IntegrationCard(i) for i in CATALOG.values() if not i.core]
        self._visible = list(self.cards)
        self._cols = 3
        self._layout()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))

    def _apply(self):
        q, cat = self.search.text().strip().lower(), self.chips.current()
        self._visible = [c for c in self.cards
                         if (cat == "All" or c.it.category == cat)
                         and (q in c.it.name.lower() or q in c.it.desc.lower())]
        self._layout()

    def _layout(self):
        while self.grid.count():
            self.grid.takeAt(0)
        for c in self.cards:
            c.setVisible(c in self._visible)
        for i, c in enumerate(self._visible):
            self.grid.addWidget(c, i // self._cols, i % self._cols)
        for k in range(self._cols):
            self.grid.setColumnStretch(k, 1)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_responsive_layout()

    def showEvent(self, e):
        super().showEvent(e)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        compact = self.width() < 960
        self.filter_bar.setDirection(
            QBoxLayout.Direction.TopToBottom if compact
            else QBoxLayout.Direction.LeftToRight)
        self.search.setFixedWidth(
            max(180, min(300, self.width() - 80 if compact else self.width() - 700)))
        cols = max(1, min(4, (self.width() - 64) // 300))
        if cols != self._cols:
            self._cols = cols
            self._layout()
