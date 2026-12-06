"""Shared layout for the login and registration screens."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.ui.components import AuthFrame, ThemeToggle
from app.ui.theme import theme
from app.ui.widgets import IconButton, IconLabel, LogoMark, label, repolish

PREVIEW_NOTE = "Preview mode only. No credentials are sent or stored."
SHOW_ART_FROM_WIDTH = 900
SUBMISSION_LOADING_MS = 450


class AuthPage(QWidget):
    """Window-sized page: a centred rounded card with form (left) and art (right).

    Subclasses add their content to ``self.body`` (a QVBoxLayout).
    """

    def __init__(self, note: str = PREVIEW_NOTE):
        super().__init__()
        self._pending_submission: Callable[[], None] | None = None
        self._submission_button: IconButton | None = None
        self._submission_timer = QTimer(self)
        self._submission_timer.setSingleShot(True)
        self._submission_timer.timeout.connect(self._finish_submission)

        form_panel = QWidget()
        panel = QVBoxLayout(form_panel)
        panel.setContentsMargins(48, 26, 48, 22)
        panel.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(LogoMark(34))
        top.addWidget(label("OfficeMind", "brand"))
        top.addStretch()
        self.theme_toggle = ThemeToggle()
        top.addWidget(self.theme_toggle)
        panel.addLayout(top)
        panel.addStretch(1)

        self.content = QWidget()
        self.content.setMaximumWidth(400)
        self.content.setMinimumWidth(300)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 18, 0, 18)
        self.body.setSpacing(14)
        centered = QHBoxLayout()
        centered.addStretch(1)
        centered.addWidget(self.content, 100)
        centered.addStretch(1)
        panel.addLayout(centered)
        panel.addStretch(1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        footer.addStretch()
        footer.addWidget(IconLabel("shield", 14, "text3"))
        footer.addWidget(label(note, "caption"))
        footer.addStretch()
        panel.addLayout(footer)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(form_panel)

        self.frame = AuthFrame(scroll)
        self.frame.setMaximumSize(1180, 780)
        self.frame.setMinimumHeight(560)

        column = QVBoxLayout(self)
        column.setContentsMargins(28, 24, 28, 24)
        column.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.frame, 100)
        row.addStretch(1)
        column.addLayout(row, 100)
        column.addStretch(1)

    # -- helpers for subclasses -----------------------------------------------
    @staticmethod
    def make_message() -> QLabel:
        message = label("", "error", True)
        message.hide()
        return message

    @staticmethod
    def show_message(message, text: str, error: bool = True) -> None:
        message.setText(text)
        message.setProperty("role", "error" if error else "muted")
        repolish(message)
        message.show()

    def start_submission(self, button: IconButton, callback: Callable[[], None]) -> None:
        if self._submission_timer.isActive():
            return
        self._submission_button = button
        self._pending_submission = callback
        button.set_loading(True)
        self._submission_timer.start(SUBMISSION_LOADING_MS)

    def _finish_submission(self) -> None:
        button = self._submission_button
        callback = self._pending_submission
        self._submission_button = None
        self._pending_submission = None
        if button is not None:
            button.set_loading(False)
        if callback is not None:
            callback()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.frame.set_art_visible(self.width() >= SHOW_ART_FROM_WIDTH)

    def paintEvent(self, _):
        """Soft brand-coloured circles behind the card."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme["bg"]))
        p.setPen(Qt.PenStyle.NoPen)
        tint = QColor(theme["accent"])
        tint.setAlpha(26)
        p.setBrush(tint)
        w, h = self.width(), self.height()
        p.drawEllipse(w - 260, -180, 520, 520)
        p.drawEllipse(-220, h - 260, 480, 480)
