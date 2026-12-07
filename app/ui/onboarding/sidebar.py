"""Left-hand stepper: brand gradient panel with numbered steps."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from app.ui.components import paint_logo
from app.ui.icons import pixmap
from app.ui.theme import theme

CORAL_TEXT = "#f4553f"


class StepperSidebar(QWidget):
    step_clicked = Signal(int)

    def __init__(self, steps: list[tuple[str, str]]):
        super().__init__()
        self.steps = steps
        self.current = 0
        self.setMouseTracking(True)
        self.setMinimumWidth(280)

    def set_current(self, index: int) -> None:
        self.current = index
        self.update()

    # -- geometry ---------------------------------------------------------------
    def _panel(self) -> QRectF:
        return QRectF(self.rect()).adjusted(16, 16, 0, -16)

    def _rows(self) -> list[QRectF]:
        panel = self._panel()
        top = panel.top() + 128
        available = panel.bottom() - 64 - top
        gap = min(92.0, available / max(len(self.steps), 1))
        return [QRectF(panel.left(), top + i * gap, panel.width(), gap)
                for i in range(len(self.steps))]

    # -- painting ---------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), QColor(theme["bg"]))

        panel = self._panel()
        path = QPainterPath()
        path.addRoundedRect(panel, 28, 28)
        gradient = QLinearGradient(panel.topLeft(), panel.bottomRight())
        gradient.setColorAt(0, QColor("#ff8a5c"))
        gradient.setColorAt(1, QColor("#ff4f7b"))
        p.fillPath(path, gradient)

        p.save()
        p.setClipPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawEllipse(QRectF(panel.right() - 150, panel.top() - 110, 300, 300))
        p.setBrush(QColor(255, 255, 255, 16))
        p.drawEllipse(QRectF(panel.left() - 120, panel.bottom() - 190, 320, 320))
        p.restore()

        self._paint_brand(p, panel)
        self._paint_steps(p, panel)

        footer = QFont(self.font())
        footer.setPixelSize(theme.px(11))
        p.setFont(footer)
        p.setPen(QColor(255, 255, 255, 190))
        p.drawText(QRectF(panel.left() + 32, panel.bottom() - 52, panel.width() - 64, 28),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   "Setup takes about 2 minutes")

    def _paint_brand(self, p: QPainter, panel: QRectF) -> None:
        tile = QRectF(panel.left() + 30, panel.top() + 30, 40, 40)
        path = QPainterPath()
        path.addRoundedRect(tile, 12, 12)
        p.fillPath(path, QColor("#ffffff"))
        paint_logo(p, tile.adjusted(5, 5, -5, -5))
        font = QFont(self.font())
        font.setPixelSize(theme.px(18))
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(tile.right() + 12, tile.top(), 160, tile.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "OfficeMind")

    def _paint_steps(self, p: QPainter, panel: QRectF) -> None:
        rows = self._rows()
        cx = panel.right() - 42
        text_left = panel.left() + 32
        text_width = cx - 34 - text_left
        title_font = QFont(self.font())
        title_font.setPixelSize(theme.px(14))
        title_font.setBold(True)
        hint_font = QFont(self.font())
        hint_font.setPixelSize(theme.px(11))

        for i, row in enumerate(rows):
            cy = row.top() + 22
            if i < len(rows) - 1:
                p.setPen(QPen(QColor(255, 255, 255, 80), 1.6, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(cx, cy + 25), QPointF(cx, rows[i + 1].top() + 22 - 25))
            self._paint_marker(p, i, QPointF(cx, cy))

            active = i == self.current
            alpha = 255 if active or i < self.current else 190
            p.setFont(title_font)
            p.setPen(QColor(255, 255, 255, alpha))
            title = QFontMetrics(title_font).elidedText(
                self.steps[i][0], Qt.TextElideMode.ElideRight, int(text_width))
            p.drawText(QRectF(text_left, cy - 21, text_width, 22),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
            p.setFont(hint_font)
            p.setPen(QColor(255, 255, 255, 170))
            hint = QFontMetrics(hint_font).elidedText(
                self.steps[i][1], Qt.TextElideMode.ElideRight, int(text_width))
            p.drawText(QRectF(text_left, cy + 1, text_width, 20),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, hint)

    def _paint_marker(self, p: QPainter, index: int, center: QPointF) -> None:
        radius = 18.0
        circle = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        p.setPen(Qt.PenStyle.NoPen)
        if index == self.current:
            p.setBrush(QColor(255, 255, 255, 70))
            glow = radius + 6
            p.drawEllipse(QRectF(center.x() - glow, center.y() - glow, glow * 2, glow * 2))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(circle)
            self._paint_number(p, circle, index, QColor(CORAL_TEXT))
        elif index < self.current:
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(circle)
            p.drawPixmap(QPointF(center.x() - 8, center.y() - 8), pixmap("tick", CORAL_TEXT, 16))
        else:
            p.setBrush(QColor(255, 255, 255, 36))
            p.setPen(QPen(QColor(255, 255, 255, 150), 1.5))
            p.drawEllipse(circle)
            self._paint_number(p, circle, index, QColor("#ffffff"))

    def _paint_number(self, p: QPainter, circle: QRectF, index: int, color: QColor) -> None:
        font = QFont(self.font())
        font.setPixelSize(theme.px(14))
        font.setBold(True)
        p.setFont(font)
        p.setPen(color)
        p.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(index + 1))

    # -- interaction ------------------------------------------------------------
    def _row_at(self, pos: QPointF) -> int:
        for i, row in enumerate(self._rows()):
            if row.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, event):
        index = self._row_at(event.position())
        clickable = 0 <= index < self.current
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        index = self._row_at(event.position())
        if 0 <= index < self.current:
            self.step_clicked.emit(index)
        super().mousePressEvent(event)
