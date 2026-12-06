"""Right-hand illustration panel: brand gradient, automation scene, short caption."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.ui.icons import ASSET_DIR
from app.ui.widgets import label

ART_PATH = ASSET_DIR / "auth" / "automation.svg"
RADIUS = 22


class AutomationPanel(QWidget):
    def __init__(self, headline: str = "Automate the busywork.",
                 text: str = "Connect your apps, let AI agents do the routine, and approve what matters."):
        super().__init__()
        self._renderer = QSvgRenderer(str(ART_PATH))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 20, 34, 30)
        layout.setSpacing(6)
        layout.addStretch(1)
        title = label(headline)
        title.setObjectName("ArtTitle")
        body = label(text, wrap=True)
        body.setObjectName("ArtText")
        layout.addWidget(title)
        layout.addWidget(body)
        self._caption = (title, body)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, RADIUS, RADIUS)

        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0, QColor("#ff8a5c"))
        gradient.setColorAt(1, QColor("#ff4f7b"))
        p.fillPath(path, gradient)

        p.save()
        p.setClipPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawEllipse(QRectF(rect.right() - rect.width() * 0.35, -rect.width() * 0.2,
                             rect.width() * 0.6, rect.width() * 0.6))
        p.setBrush(QColor(255, 255, 255, 18))
        p.drawEllipse(QRectF(-rect.width() * 0.25, rect.height() * 0.55,
                             rect.width() * 0.6, rect.width() * 0.6))

        # Illustration, fitted above the caption.
        title, body = self._caption
        caption_h = (title.sizeHint().height() + body.heightForWidth(max(self.width() - 68, 120))
                     + 6 + 30 + 18)
        area = rect.adjusted(18, 14, -18, -caption_h)
        native = self._renderer.defaultSize()
        if native.width() > 0 and area.width() > 0 and area.height() > 0:
            scale = min(area.width() / native.width(), area.height() / native.height())
            w, h = native.width() * scale, native.height() * scale
            target = QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h)
            self._renderer.render(p, target)
        p.restore()
