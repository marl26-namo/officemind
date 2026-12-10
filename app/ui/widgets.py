"""Reusable themed widgets: cards, badges, buttons, toggle, charts, chips."""
from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QFrame, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout,
    QWidget,
)

from .icons import icon, pixmap
from .theme import theme


def repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def divider(vertical: bool = False) -> QFrame:
    d = QFrame()
    d.setObjectName("Divider")
    if vertical:
        d.setFixedWidth(1)
    else:
        d.setFixedHeight(1)
    return d


def scrolled(widget: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setWidget(widget)
    return sa


class FadeStackedWidget(QStackedWidget):
    """Fade each newly selected page into view."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._transition_animation: QPropertyAnimation | None = None
        self._transition_effect: QGraphicsOpacityEffect | None = None
        self._transition_widget: QWidget | None = None
        self.currentChanged.connect(self._fade_current)

    def _fade_current(self, index: int):
        self._clear_transition()
        widget = self.widget(index)
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(180)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.finished.connect(lambda: self._finish_transition(animation))
        self._transition_effect = effect
        self._transition_widget = widget
        self._transition_animation = animation
        animation.start()

    def _clear_transition(self):
        if self._transition_animation is not None:
            self._transition_animation.stop()
            self._transition_animation.deleteLater()
        if (self._transition_widget is not None
                and self._transition_widget.graphicsEffect() is self._transition_effect):
            self._transition_widget.setGraphicsEffect(None)
        self._transition_animation = None
        self._transition_effect = None
        self._transition_widget = None

    def _finish_transition(self, animation: QPropertyAnimation):
        if self._transition_animation is not animation:
            return
        self._clear_transition()


def section_title(title: str, sub: str = "") -> QWidget:
    w = QWidget()
    col = QVBoxLayout(w)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(2)
    col.addWidget(label(title, "h2"))
    if sub:
        col.addWidget(label(sub, "caption"))
    return w


# ---------------------------------------------------------------- basics
class Card(QFrame):
    def __init__(self, padding: int = 18, spacing: int = 12):
        super().__init__()
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(spacing)


class Badge(QLabel):
    def __init__(self, text: str, tone: str = "neutral"):
        super().__init__(text)
        self.setProperty("badge", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_tone(self, tone: str, text: str | None = None):
        self.setProperty("badge", tone)
        if text is not None:
            self.setText(text)
        repolish(self)


class IconLabel(QLabel):
    def __init__(self, name: str, size: int = 18, role: str = "text2"):
        super().__init__()
        self.name, self.px, self.role = name, size, role
        self.setFixedSize(size, size)
        self.refresh_theme()

    def set_icon(self, name: str, role: str | None = None):
        self.name = name
        if role:
            self.role = role
        self.refresh_theme()

    def refresh_theme(self):
        self.setPixmap(pixmap(self.name, theme[self.role], self.px))


class IconButton(QPushButton):
    def __init__(self, name: str = "", text: str = "", variant: str = "", size: int = 16, tooltip: str = ""):
        super().__init__(text)
        self.icon_name, self.icon_size = name, size
        self._loading = False
        self._loading_angle = 0
        self._loading_was_enabled = True
        self._loading_accessible_description = ""
        self._loading_timer = QTimer(self)
        self._loading_timer.setInterval(40)
        self._loading_timer.timeout.connect(self._advance_loading)
        if variant:
            self.setProperty("variant", variant)
        if tooltip:
            self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(size, size))
        self.refresh_theme()

    @property
    def is_loading(self) -> bool:
        return self._loading

    def set_loading(self, loading: bool):
        if loading == self._loading:
            return
        if loading:
            self._loading = True
            self._loading_angle = 0
            self._loading_was_enabled = self.isEnabled()
            self._loading_accessible_description = self.accessibleDescription()
            self.setAccessibleDescription("Loading")
            self.setEnabled(False)
            self._loading_timer.start()
            self._update_loading_icon()
            return
        self._loading = False
        self._loading_timer.stop()
        self.setAccessibleDescription(self._loading_accessible_description)
        self.setEnabled(self._loading_was_enabled)
        self.refresh_theme()

    def _advance_loading(self):
        self._loading_angle = (self._loading_angle + 30) % 360
        self._update_loading_icon()

    def _update_loading_icon(self):
        size = max(14, min(18, self.icon_size))
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self._color()), 2))
        painter.drawArc(
            QRectF(2, 2, size - 4, size - 4),
            self._loading_angle * 16,
            275 * 16,
        )
        painter.end()
        self.setIcon(QIcon(pixmap))

    def _color(self) -> str:
        v = self.property("variant")
        if v in ("primary", "success"):
            return "#ffffff"
        if v == "danger":
            return theme["err"]
        if v == "outline":
            return theme["accent"]
        if self.isCheckable() and self.isChecked():
            return theme["accent"]
        return theme["text2"]

    def refresh_theme(self):
        if self._loading:
            self._update_loading_icon()
            return
        if self.icon_name:
            self.setIcon(icon(self.icon_name, self._color(), self.icon_size))


class NavButton(IconButton):
    def __init__(self, name: str, text: str):
        super().__init__(name, text, "", 18)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.full_text = text
        self.toggled.connect(lambda _: self.refresh_theme())

    def set_collapsed(self, collapsed: bool):
        self.setText("" if collapsed else self.full_text)
        self.setProperty("collapsed", collapsed)
        self.setToolTip(self.full_text if collapsed else "")
        repolish(self)


class Toggle(QCheckBox):
    def __init__(self, checked: bool = False):
        super().__init__()
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 22)

    def sizeHint(self) -> QSize:
        return QSize(40, 22)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = theme.color("ok") if self.isChecked() else theme.color("surface3")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(self.rect(), 11, 11)
        x = 20 if self.isChecked() else 2
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, 2, 18, 18))


class Chips(QWidget):
    changed = Signal(str)

    def __init__(self, items, current: str | None = None, variant: str = "chip"):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for entry in items:
            # An entry is a text, or (text, icon name) to show an icon in the chip.
            text, icon_name = entry if isinstance(entry, tuple) else (entry, "")
            b = QPushButton(text)
            if icon_name:
                b.setIcon(icon(icon_name, theme["text2"], 14))
                b.setIconSize(QSize(14, 14))
            b.setCheckable(True)
            b.setProperty("variant", variant)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(b)
            row.addWidget(b)
            self.buttons[text] = b
            b.clicked.connect(lambda _=False, t=text: self.changed.emit(t))
        self.buttons[(current or (items[0] if isinstance(items[0], str) else items[0][0]))].setChecked(True)

    def current(self) -> str:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return ""


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        row = QHBoxLayout(self)
        self._row = row
        row.setContentsMargins(0, 0, 0, 0)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.title_label = label(title, "title", True)
        col.addWidget(self.title_label)
        self.sub_label = label(subtitle, "subtitle", True)
        self.sub_label.setVisible(bool(subtitle))
        col.addWidget(self.sub_label)
        row.addLayout(col, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def add_action(self, w: QWidget):
        self.actions.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 860
        self._row.setDirection(
            QBoxLayout.Direction.TopToBottom if compact
            else QBoxLayout.Direction.LeftToRight)
        self.actions.setAlignment(
            Qt.AlignmentFlag.AlignLeft if compact else Qt.AlignmentFlag.AlignRight)


class Avatar(QWidget):
    def __init__(self, initials: str, size: int = 32):
        super().__init__()
        self.initials = initials
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, theme.color("accent"))
        g.setColorAt(1, theme.color("violet"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(self.rect())
        f = QFont()
        f.setBold(True)
        f.setPixelSize(int(self.width() * 0.38))
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.initials)


class LogoMark(QWidget):
    """Brand mark: the organisation logo, or the OfficeMind gradient mark."""

    def __init__(self, size: int = 34):
        super().__init__()
        self.setFixedSize(size, size)
        theme.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        if theme.logo is not None and not theme.logo.isNull():
            scaled = theme.logo.scaled(
                w, w, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, w, w), w * 0.22, w * 0.22)
            p.setClipPath(path)
            p.drawPixmap(int((w - scaled.width()) / 2), int((w - scaled.height()) / 2), scaled)
            p.setClipping(False)
            return
        g = QLinearGradient(0, 0, w, w)
        g.setColorAt(0, QColor("#ff8a5c"))
        g.setColorAt(1, QColor("#ff4f7b"))
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, w), w * 0.3, w * 0.3)
        p.fillPath(path, QBrush(g))
        pen = QPen(QColor("white"), w * 0.07)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        a, b, c = QPointF(w * .26, w * .64), QPointF(w * .5, w * .34), QPointF(w * .74, w * .64)
        p.drawLine(a, b)
        p.drawLine(b, c)
        p.setBrush(QColor("white"))
        for pt in (a, b, c):
            p.drawEllipse(pt, w * 0.075, w * 0.075)


class Dot(QWidget):
    def __init__(self, color: str, size: int = 10):
        super().__init__()
        self.color = color
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color) if self.color.startswith("#") else theme.color(self.color))
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))


def legend_row(color: str, text: str, value: str = "") -> QWidget:
    w = QWidget()
    r = QHBoxLayout(w)
    r.setContentsMargins(0, 0, 0, 0)
    r.setSpacing(8)
    r.addWidget(Dot(color))
    r.addWidget(label(text, "muted"))
    r.addStretch()
    if value:
        r.addWidget(label(value, "h3"))
    return w


class EmptyState(QWidget):
    def __init__(self, icon_name: str, title: str, text: str):
        super().__init__()
        col = QVBoxLayout(self)
        col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.setSpacing(10)
        ic = IconLabel(icon_name, 40, "text3")
        col.addWidget(ic, 0, Qt.AlignmentFlag.AlignHCenter)
        t = label(title, "h2")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(t)
        s = label(text, "subtitle", True)
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s.setMaximumWidth(420)
        col.addWidget(s, 0, Qt.AlignmentFlag.AlignHCenter)


# ---------------------------------------------------------------- charts
class Sparkline(QWidget):
    def __init__(self, values, color_role: str = "ok"):
        super().__init__()
        self.values, self.role = values, color_role
        self.setFixedHeight(34)

    def paintEvent(self, _):
        if len(self.values) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height() - 4
        lo, hi = min(self.values), max(self.values)
        span = (hi - lo) or 1
        pts = [QPointF(i * w / (len(self.values) - 1), 2 + h - (v - lo) / span * h)
               for i, v in enumerate(self.values)]
        col = theme.color(self.role)
        area = QPainterPath(QPointF(0, self.height()))
        for pt in pts:
            area.lineTo(pt)
        area.lineTo(QPointF(w, self.height()))
        area.closeSubpath()
        g = QLinearGradient(0, 0, 0, self.height())
        top = QColor(col)
        top.setAlpha(70)
        bottom = QColor(col)
        bottom.setAlpha(0)
        g.setColorAt(0, top)
        g.setColorAt(1, bottom)
        p.fillPath(area, QBrush(g))
        pen = QPen(col, 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawPolyline(QPolygonF(pts))


class BarChart(QWidget):
    """Stacked bars: (success, failed) per slot."""

    def __init__(self, data, labels):
        super().__init__()
        self.data, self.labels = data, labels
        self.setMinimumHeight(230)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont()
        f.setPixelSize(theme.px(11))
        p.setFont(f)
        left, bottom, top = 36, 24, 8
        plot = QRectF(left, top, self.width() - left - 4, self.height() - top - bottom)
        peak = max(a + b for a, b in self.data)
        top_val = max(50, int((peak + 49) // 50 * 50))
        for i in range(5):
            y = plot.bottom() - plot.height() * i / 4
            p.setPen(QPen(theme.color("border"), 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(theme.color("text3"))
            p.drawText(QRectF(0, y - 8, left - 8, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(top_val * i // 4))
        n = len(self.data)
        slot = plot.width() / n
        bw = min(24.0, slot * 0.55)
        p.setPen(Qt.PenStyle.NoPen)
        for i, (ok, bad) in enumerate(self.data):
            x = plot.left() + slot * i + (slot - bw) / 2
            h_ok = plot.height() * ok / top_val
            h_bad = plot.height() * bad / top_val
            p.setBrush(theme.color("accent"))
            p.drawRoundedRect(QRectF(x, plot.bottom() - h_ok, bw, h_ok), 4, 4)
            if bad:
                p.setBrush(theme.color("err"))
                p.drawRoundedRect(QRectF(x, plot.bottom() - h_ok - h_bad - 2, bw, h_bad), 3, 3)
            if i % 2 == 0:
                p.setPen(theme.color("text3"))
                p.drawText(QRectF(x - 10, plot.bottom() + 6, bw + 20, 14),
                           Qt.AlignmentFlag.AlignHCenter, self.labels[i])
                p.setPen(Qt.PenStyle.NoPen)


class DonutChart(QWidget):
    def __init__(self, parts, center_value: str = "", center_label: str = ""):
        super().__init__()
        self.parts, self.cv, self.cl = parts, center_value, center_label
        self.setMinimumSize(170, 170)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 22
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        total = sum(v for _, v, _ in self.parts)
        start = 90 * 16
        for _, v, color in self.parts:
            span = int(-(v / total) * 360 * 16)
            pen = QPen(QColor(color) if color.startswith("#") else theme.color(color), 16)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(rect, start - 24, span + 48)
            start += span
        f = QFont()
        f.setBold(True)
        f.setPixelSize(theme.px(26))
        p.setFont(f)
        p.setPen(theme.color("text"))
        p.drawText(rect.adjusted(0, -10, 0, -10), Qt.AlignmentFlag.AlignCenter, self.cv)
        f.setBold(False)
        f.setPixelSize(theme.px(11))
        p.setFont(f)
        p.setPen(theme.color("text3"))
        p.drawText(rect.adjusted(0, 28, 0, 28), Qt.AlignmentFlag.AlignCenter, self.cl)


class StatCard(Card):
    def __init__(self, title, value, delta, good, icon_name, spark):
        super().__init__(18, 8)
        top = QHBoxLayout()
        top.addWidget(label(title, "muted"))
        top.addStretch()
        top.addWidget(IconLabel(icon_name, 16, "text3"))
        self.body.addLayout(top)
        self.body.addWidget(label(value, "stat"))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(Badge(delta, "ok" if good else "err"))
        row.addWidget(label("vs previous", "caption"))
        row.addStretch()
        self.body.addLayout(row)
        self.body.addWidget(Sparkline(spark, "ok" if good else "err"))
