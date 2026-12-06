"""Selectable cards used by the onboarding wizard."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.ui.icons import node_pixmap
from app.ui.widgets import IconLabel, label


class ChoiceCard(QPushButton):
    """Large checkable option: icon, title, description and a tick when chosen."""

    def __init__(self, icon_name: str, title: str, description: str, key: str = ""):
        super().__init__()
        self.key = key
        self.setObjectName("ChoiceCard")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(78)

        row = QHBoxLayout(self)
        row.setContentsMargins(18, 12, 18, 12)
        row.setSpacing(14)
        self.glyph = IconLabel(icon_name, 24, "accent")
        row.addWidget(self.glyph)
        copy = QVBoxLayout()
        copy.setSpacing(3)
        copy.addWidget(label(title, "h3"))
        copy.addWidget(label(description, "caption", True))
        row.addLayout(copy, 1)
        self.mark = IconLabel("tick", 18, "accent")
        row.addWidget(self.mark)
        self.toggled.connect(self.mark.setVisible)
        self.mark.setVisible(False)


class AppTile(QPushButton):
    """Compact checkable tile showing an integration's icon and name."""

    def __init__(self, key: str, name: str):
        super().__init__()
        self.key = key
        self.setObjectName("AppTile")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(54)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)
        glyph = QLabel()
        glyph.setPixmap(node_pixmap(key, 28))
        glyph.setFixedSize(28, 28)
        row.addWidget(glyph)
        row.addWidget(label(name, "h3"), 1)
        self.mark = IconLabel("tick", 16, "accent")
        row.addWidget(self.mark)
        self.toggled.connect(self.mark.setVisible)
        self.mark.setVisible(False)
