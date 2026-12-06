"""Small reusable controls: theme toggle, buttons, password strength meter."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from app.ui.theme import theme
from app.ui.widgets import IconButton, label


class ThemeToggle(IconButton):
    """Sun / moon button that flips the global light / dark theme."""

    def __init__(self):
        super().__init__("moon", "", "icon", 18, "Switch light / dark")
        self.setFixedSize(38, 38)
        self.clicked.connect(lambda _=False: theme.toggle())
        self.refresh_theme()

    def refresh_theme(self):
        self.icon_name = "sun" if theme.name == "dark" else "moon"
        super().refresh_theme()


def primary_button(text: str, icon_name: str = "arrow-right") -> IconButton:
    """Full-size call-to-action with the icon on the right of the text."""
    button = IconButton(icon_name, text, "primary", 16)
    button.setObjectName("AuthPrimary")
    button.setMinimumHeight(46)
    button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    return button


def link_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("LinkButton")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFlat(True)
    return button


class _Segments(QWidget):
    COLORS = ("err", "warn", "info", "ok")

    def __init__(self):
        super().__init__()
        self.score = 0
        self.setFixedHeight(6)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        gap = 6
        width = (self.width() - gap * 3) / 4
        for index in range(4):
            filled = index < self.score
            color = theme[self.COLORS[max(self.score, 1) - 1]] if filled else theme["surface3"]
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(index * (width + gap), 1, width, 4), 2, 2)


class StrengthMeter(QWidget):
    """Four-segment password strength indicator with a short word beside it."""

    WORDS = ("", "Weak", "Fair", "Good", "Strong")

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._segments = _Segments()
        self._word = label("", "caption")
        self._word.setMinimumWidth(48)
        row.addWidget(self._segments, 1)
        row.addWidget(self._word)

    def set_score(self, score: int) -> None:
        score = max(0, min(4, score))
        self._segments.score = score
        self._word.setText(self.WORDS[score])
        self._segments.update()
