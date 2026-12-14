"""Connect → Tools: the switches that let the AI work on this computer.

Every tool is off until the person turns it on. The switches are saved in the project,
so a backup carries them, and the AI Assistant only offers the tools that are on.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ...services.ai_tools import TOOLS, Toolbox
from ..responsive import PageMargins
from ..widgets import (
    Badge, Card, IconButton, IconLabel, PageHeader, Toggle, label, scrolled,
)


class ToolRow(QWidget):
    """One tool: its name, what it does, and a switch."""

    def __init__(self, tool: dict, on: bool, on_change):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        row.addWidget(IconLabel(tool["icon"], 20, "accent"), 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(tool["name"], "h3"))
        text.addWidget(label(tool["desc"], "muted", True))
        row.addLayout(text, 1)
        self.state = Badge("On" if on else "Off", "ok" if on else "neutral")
        row.addWidget(self.state)
        self.switch = Toggle(on)
        self.switch.setAccessibleName(tool["name"])
        self.switch.setToolTip(f"Allow the AI to use {tool['name'].lower()}")
        self.switch.toggled.connect(lambda checked: on_change(tool["key"], checked, self))
        row.addWidget(self.switch)


class ToolsPage(QWidget):
    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        self.toolbox = Toolbox(workspace)
        self.rows: dict[str, ToolRow] = {}

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(18)

        head = PageHeader(
            "Tools",
            "Turn on what the AI Assistant may do on this computer. A tool is off until "
            "you turn it on, and every project keeps its own switches.")
        self.open_button = IconButton("folder", "Open documents folder", "", 14,
                                      "Where the AI saves the files it makes")
        self.open_button.clicked.connect(self.open_folder)
        head.add_action(self.open_button)
        col.addWidget(head)

        card = Card(18, 8)
        for tool in TOOLS:
            row = ToolRow(tool, self.toolbox.is_on(tool["key"]), self._changed)
            self.rows[tool["key"]] = row
            card.body.addWidget(row)
        col.addWidget(card)

        self.folder_note = label("", "caption", True)
        col.addWidget(self.folder_note)
        col.addWidget(label(
            "Commands run in the documents folder of this project. The AI can only write "
            "inside that folder, and it never gets your passwords or keys.", "caption", True))
        col.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))
        self._update_folder_note()

    def _changed(self, key: str, on: bool, row: ToolRow) -> None:
        self.toolbox.set_on(key, on)
        row.state.set_tone("ok" if on else "neutral", "On" if on else "Off")
        self._update_folder_note()

    def open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.toolbox.folder())))

    def _update_folder_note(self) -> None:
        on = [tool["name"] for tool in self.toolbox.enabled()]
        where = self.toolbox.folder()
        self.folder_note.setText(
            ("On now: " + ", ".join(on) + ". ") if on else "All tools are off. ")
        self.folder_note.setText(self.folder_note.text() + f"Files are saved in {where}.")

    def showEvent(self, event):
        super().showEvent(event)
        states = self.toolbox.states()
        for key, row in self.rows.items():
            on = states.get(key, False)
            row.switch.blockSignals(True)
            row.switch.setChecked(on)
            row.switch.blockSignals(False)
            row.state.set_tone("ok" if on else "neutral", "On" if on else "Off")
        self._update_folder_note()
