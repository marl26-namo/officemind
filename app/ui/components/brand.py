"""OfficeMind logo painting helpers (renders assets/officemind.svg)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer

from app.ui.icons import APP_ICON_PATH


@lru_cache(maxsize=1)
def _logo_renderer() -> QSvgRenderer:
    return QSvgRenderer(str(APP_ICON_PATH))


def paint_logo(painter: QPainter, rect: QRectF, opacity: float = 1.0) -> None:
    """Draw the OfficeMind logo into ``rect`` at the given opacity."""
    painter.save()
    painter.setOpacity(opacity)
    _logo_renderer().render(painter, rect)
    painter.restore()
