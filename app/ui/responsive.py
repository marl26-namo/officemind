"""Small helpers that make pages adapt to the width they are given."""
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QLayout, QWidget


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
