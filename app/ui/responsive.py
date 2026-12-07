"""Small helpers that make pages adapt to the width they are given."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget


class PageMargins(QObject):
    """Tighten a page layout's side margins when the page is narrow.

    The layout keeps the margins it was built with on wide pages; below
    ``NARROW_AT`` pixels the left and right margins shrink to ``narrow`` so
    content gets the room instead of empty gutters.
    """

    NARROW_AT = 780

    def __init__(self, page: QWidget, layout: QLayout, narrow: int = 14):
        super().__init__(page)
        self._page = page
        self._layout = layout
        m = layout.contentsMargins()
        self._wide = (m.left(), m.top(), m.right(), m.bottom())
        self._narrow_side = narrow
        self._is_narrow: bool | None = None
        page.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self._page and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._apply()
        return False

    def _apply(self) -> None:
        narrow = self._page.width() < self.NARROW_AT
        if narrow == self._is_narrow:
            return
        self._is_narrow = narrow
        left, top, right, bottom = self._wide
        if narrow:
            left = right = min(left, self._narrow_side)
        self._layout.setContentsMargins(left, top, right, bottom)


class FlowLayout(QLayout):
    """Lay widgets out left to right and wrap onto a new row when the width runs out.

    Unlike a ``QHBoxLayout`` its minimum width is the widest *single* item, so a
    row of buttons can never force its page wider than the window.
    """

    def __init__(self, parent: QWidget | None = None, spacing: int = 8,
                 row_spacing: int | None = None):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h = spacing
        self._v = spacing if row_spacing is None else row_spacing
        self.setContentsMargins(0, 0, 0, 0)

    # -- QLayout interface
    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    # -- placement
    def _arrange(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, row_h = area.x(), area.y(), 0
        for item in self._items:
            if item.isEmpty():          # hidden widgets take no room
                continue
            hint = item.sizeHint()
            if x > area.x() and x + hint.width() > area.right() + 1:
                x, y, row_h = area.x(), y + row_h + self._v, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            row_h = max(row_h, hint.height())
        return y + row_h - rect.y() + m.bottom()
