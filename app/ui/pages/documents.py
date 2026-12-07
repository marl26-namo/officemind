"""Document automation: pipeline overview, drop zone, processed documents table."""
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..icons import node_pixmap, pixmap
from ...data.sample import DOCUMENTS
from ..theme import theme
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, IconLabel, PageHeader, label, scrolled, section_title

STEPS = [
    ("inbox", "Capture", "Email · Drive · Upload", "128 today"),
    ("scan", "Read", "OCR + layout AI", "128 today"),
    ("sparkles", "Extract", "Fields and tables", "124 today"),
    ("tick", "Validate", "Rules + confidence", "118 today"),
    ("branch", "Route", "Approve or auto-file", "118 today"),
    ("folder", "Archive", "Drive · SharePoint", "109 today"),
]


class StepFlow(QWidget):
    """Pipeline steps in one row when there is room, wrapping into more rows when not."""
    MIN_CARD = 150
    GAP = 26
    ROW_GAP = 14

    def __init__(self):
        super().__init__()
        self._cols = len(STEPS)
        self._apply_height()

    def _card_height(self) -> int:
        return theme.px(112, 100)

    def _columns_for(self, width: int) -> int:
        return max(1, min(len(STEPS), (width + self.GAP) // (self.MIN_CARD + self.GAP)))

    def _apply_height(self):
        rows = -(-len(STEPS) // self._cols)
        height = rows * self._card_height() + (rows - 1) * self.ROW_GAP + 8
        if self.height() != height or self.minimumHeight() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cols = self._columns_for(self.width())
        if cols != self._cols:
            self._cols = cols
            self._apply_height()

    def refresh_theme(self):
        self._apply_height()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        n, gap, cols = len(STEPS), self.GAP, self._cols
        card_h = self._card_height()
        k = card_h / 112                      # vertical offsets scale with the card
        w = (self.width() - gap * (cols - 1)) / cols
        for i, (ic, title, sub, count) in enumerate(STEPS):
            col, row_index = i % cols, i // cols
            x = col * (w + gap)
            top = 4 + row_index * (card_h + self.ROW_GAP)
            rect = QRectF(x, top, w, card_h)
            p.setPen(QPen(theme.color("border_strong"), 1.2))
            p.setBrush(theme.color("surface2"))
            p.drawRoundedRect(rect, 14, 14)
            badge = QRectF(x + 14, top + 12 * k, 34, 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("accent_soft"))
            p.drawRoundedRect(badge, 10, 10)
            p.drawPixmap(QRect(int(x + 21), int(top + 12 * k + 7), 20, 20), pixmap(ic, theme["accent"], 20))
            f = QFont()
            f.setPixelSize(theme.px(13))
            f.setBold(True)
            p.setFont(f)
            line = QFontMetrics(f).height() + 2
            p.setPen(theme.color("text"))
            text_w = max(0, int(w - 20))
            title = QFontMetrics(f).elidedText(title, Qt.TextElideMode.ElideRight, text_w)
            y = top + 52 * k
            p.drawText(QRectF(x + 14, y, w - 20, line), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            f.setBold(False)
            f.setPixelSize(theme.px(11))
            p.setFont(f)
            small = QFontMetrics(f).height() + 2
            sub = QFontMetrics(f).elidedText(sub, Qt.TextElideMode.ElideRight, text_w)
            p.setPen(theme.color("text3"))
            y += line + 2
            p.drawText(QRectF(x + 14, y, w - 20, small), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)
            p.setPen(theme.color("ok"))
            count = QFontMetrics(f).elidedText(count, Qt.TextElideMode.ElideRight, text_w)
            y += small + 2
            p.drawText(QRectF(x + 14, y, w - 20, small), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, count)
            if col < cols - 1 and i < n - 1:
                ay = top + card_h / 2
                p.setPen(QPen(theme.color("border_strong"), 2))
                p.drawLine(QPointF(x + w + 4, ay), QPointF(x + w + gap - 4, ay))
                p.drawLine(QPointF(x + w + gap - 9, ay - 4), QPointF(x + w + gap - 4, ay))
                p.drawLine(QPointF(x + w + gap - 9, ay + 4), QPointF(x + w + gap - 4, ay))


class DropZone(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(theme.px(132, 120))
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def refresh_theme(self):
        self.setFixedHeight(theme.px(132, 120))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = self.height() / 132
        pen = QPen(theme.color("border_strong"), 1.6, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(theme.color("surface2"))
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 14, 14)
        cx = self.width() / 2
        p.drawPixmap(QRect(int(cx - 14), int(22 * k), 28, 28), pixmap("upload", theme["accent"], 28))
        f = QFont()
        f.setPixelSize(theme.px(14))
        f.setBold(True)
        p.setFont(f)
        p.setPen(theme.color("text"))
        p.drawText(QRectF(0, 58 * k, self.width(), 24 * k), Qt.AlignmentFlag.AlignHCenter, "Drop documents to process")
        f.setBold(False)
        f.setPixelSize(theme.px(12))
        p.setFont(f)
        p.setPen(theme.color("text3"))
        p.drawText(QRectF(0, 86 * k, self.width(), 22 * k), Qt.AlignmentFlag.AlignHCenter,
                   "PDF, Word, Excel, images · or forward to docs@your-inbox")


class DocumentsPage(QWidget):
    def __init__(self):
        super().__init__()
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(20)
        head = PageHeader("Document automation",
                          "Capture, read, validate and file every document automatically.")
        head.add_action(IconButton("upload", "Upload", "", 14))
        head.add_action(IconButton("plus", "New pipeline", "primary", 14))
        col.addWidget(head)

        row = QHBoxLayout()
        row.setSpacing(16)
        # pipeline list
        pl = Card(14, 6)
        pl.setFixedWidth(250)
        self.pipelines = pl
        self.panel_row = row
        pl.body.addWidget(label("PIPELINES", "section"))
        lst = QListWidget()
        for name in ["Supplier invoices", "Contracts & leases", "Receipts & expenses", "Tax forms", "Payslips"]:
            lst.addItem(name)
        lst.setCurrentRow(0)
        lst.setMinimumHeight(200)
        pl.body.addWidget(lst)
        row.addWidget(pl)

        right = QVBoxLayout()
        right.setSpacing(16)
        flow = Card()
        t = QHBoxLayout()
        t.addWidget(section_title("Supplier invoices", "Pipeline · 6 steps · last edited today"))
        t.addStretch()
        t.addWidget(Badge("Live", "ok"))
        flow.body.addLayout(t)
        flow.body.addWidget(StepFlow())
        right.addWidget(flow)
        right.addWidget(DropZone())
        row.addLayout(right, 1)
        col.addLayout(row)

        table_card = Card(0, 0)
        hd = QHBoxLayout()
        hd.setContentsMargins(18, 16, 18, 10)
        hd.addWidget(section_title("Recent documents"))
        hd.addStretch()
        hd.addWidget(Chips(["All", "Needs review", "Filed"], "All"))
        table_card.body.addLayout(hd)
        table_card.body.addWidget(self._table())
        col.addWidget(table_card)
        col.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))

    def _table(self) -> QTableWidget:
        heads = ["Document", "Type", "Source", "Status", "Confidence", "Updated"]
        t = QTableWidget(len(DOCUMENTS), len(heads))
        t.setHorizontalHeaderLabels(heads)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h = t.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(heads)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setStretchLastSection(False)
        h.setHighlightSections(False)
        self.table = t
        self._size_table()
        for r, (name, typ, src, status, tone, conf, upd) in enumerate(DOCUMENTS):
            t.setItem(r, 0, QTableWidgetItem("      " + name))
            t.setItem(r, 1, QTableWidgetItem(typ))
            t.setItem(r, 2, QTableWidgetItem(""))
            t.setItem(r, 4, QTableWidgetItem(conf))
            t.setItem(r, 5, QTableWidgetItem(upd))
            t.setItem(r, 3, QTableWidgetItem(""))
            t.setIndexWidget(t.model().index(r, 0), self._with_text(name, "file"))
            t.setIndexWidget(t.model().index(r, 2), self._source(src))
            t.setIndexWidget(t.model().index(r, 3), self._badge_cell(status, tone))
        return t

    def _size_table(self):
        row = theme.px(52, 46)
        self.table.setFixedHeight(theme.px(48, 42) + row * len(DOCUMENTS))
        for r in range(len(DOCUMENTS)):
            self.table.setRowHeight(r, row)

    def refresh_theme(self):
        if hasattr(self, "table"):
            self._size_table()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        if not hasattr(self, "table"):
            return
        compact = self.width() < 900
        self.panel_row.setDirection(
            QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self.pipelines.setMinimumWidth(0 if compact else 250)
        self.pipelines.setMaximumWidth(16777215 if compact else 250)
        for column in (2, 4):               # source and confidence are the first to go
            self.table.setColumnHidden(column, compact)

    @staticmethod
    def _with_text(text: str, icon_name: str) -> QWidget:
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(12, 0, 0, 0)
        r.setSpacing(10)
        r.addWidget(IconLabel(icon_name, 18, "text2"))
        r.addWidget(label(text, "h3"))
        r.addStretch()
        return w

    @staticmethod
    def _source(key: str) -> QWidget:
        from ...data.integrations import CATALOG
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(10, 0, 10, 0)
        r.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(node_pixmap(key, 22))
        ic.setFixedSize(22, 22)
        r.addWidget(ic)
        r.addWidget(label(CATALOG[key].name, "muted"))
        return w

    @staticmethod
    def _badge_cell(text: str, tone: str) -> QWidget:
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(10, 0, 10, 0)
        r.addWidget(Badge(text, tone))
        r.addStretch()
        return w
