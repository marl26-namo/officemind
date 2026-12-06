"""The rounded split card used by the login and registration screens.

Left: the form, painted over a large, faint OfficeMind logo.
Right: the automation illustration panel.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QWidget

from app.ui.theme import theme

from .art import AutomationPanel
from .brand import paint_logo

RADIUS = 26


class AuthFrame(QWidget):
    def __init__(self, form: QWidget):
        super().__init__()
        self.form = form
        self.art = AutomationPanel()
        self.art_holder = QWidget()
        holder = QHBoxLayout(self.art_holder)
        holder.setContentsMargins(0, 14, 14, 14)
        holder.addWidget(self.art)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(form, 11)
        row.addWidget(self.art_holder, 12)

    def set_art_visible(self, visible: bool) -> None:
        self.art_holder.setVisible(visible)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(card, RADIUS, RADIUS)
        p.fillPath(path, QColor(theme["surface"]))

        # OfficeMind logo as the form background: large, tilted, cropped by the card.
        p.save()
        p.setClipPath(path)
        form_w = self.form.width() or int(card.width() * 0.48)
        size = max(form_w, card.height()) * 0.95
        p.translate(form_w * 0.72, card.height() * 0.78)
        p.rotate(-14)
        paint_logo(p, QRectF(-size / 2, -size / 2, size, size),
                   0.07 if theme.name == "dark" else 0.10)
        p.restore()

        pen = QPen(QColor(theme["accent"]), 1.6)
        p.setPen(pen)
        p.drawPath(path)
