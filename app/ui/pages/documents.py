"""Document automation: pipeline overview, drop zone, processed documents table."""
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..icons import node_pixmap, pixmap
from ...data.sample import DOCUMENTS
from ..theme import theme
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
    def __init__(self):
        super().__init__()
        self.setFixedHeight(124)
        self.setMinimumWidth(760)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        n, gap = len(STEPS), 26
        w = (self.width() - gap * (n - 1)) / n
        for i, (ic, title, sub, count) in enumerate(STEPS):
            x = i * (w + gap)
            rect = QRectF(x, 4, w, 112)
            p.setPen(QPen(theme.color("border_strong"), 1.2))
            p.setBrush(theme.color("surface2"))
            p.drawRoundedRect(rect, 14, 14)
            badge = QRectF(x + 14, 16, 34, 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("accent_soft"))
            p.drawRoundedRect(badge, 10, 10)
            p.drawPixmap(QRect(int(x + 21), 23, 20, 20), pixmap(ic, theme["accent"], 20))
            f = QFont()
            f.setPixelSize(13)
            f.setBold(True)
            p.setFont(f)
            p.setPen(theme.color("text"))
            title = QFontMetrics(f).elidedText(
                title, Qt.TextElideMode.ElideRight, max(0, int(w - 20)))
            p.drawText(QRectF(x + 14, 56, w - 20, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            f.setBold(False)
            f.setPixelSize(11)
            p.setFont(f)
            p.setPen(theme.color("text3"))
            sub = QFontMetrics(f).elidedText(
                sub, Qt.TextElideMode.ElideRight, max(0, int(w - 20)))
            p.drawText(QRectF(x + 14, 74, w - 20, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)
            p.setPen(theme.color("ok"))
            count = QFontMetrics(f).elidedText(
                count, Qt.TextElideMode.ElideRight, max(0, int(w - 20)))
            p.drawText(QRectF(x + 14, 92, w - 20, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, count)
            if i < n - 1:
                y = 60
                p.setPen(QPen(theme.color("border_strong"), 2))
                p.drawLine(QPointF(x + w + 4, y), QPointF(x + w + gap - 4, y))
                p.drawLine(QPointF(x + w + gap - 9, y - 4), QPointF(x + w + gap - 4, y))
                p.drawLine(QPointF(x + w + gap - 9, y + 4), QPointF(x + w + gap - 4, y))


class DropZone(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(132)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(theme.color("border_strong"), 1.6, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(theme.color("surface2"))
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 14, 14)
        cx = self.width() / 2
        p.drawPixmap(QRect(int(cx - 14), 24, 28, 28), pixmap("upload", theme["accent"], 28))
        f = QFont()
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(theme.color("text"))
        p.drawText(QRectF(0, 62, self.width(), 22), Qt.AlignmentFlag.AlignHCenter, "Drop documents to process")
        f.setBold(False)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(theme.color("text3"))
        p.drawText(QRectF(0, 86, self.width(), 20), Qt.AlignmentFlag.AlignHCenter,
                   "PDF, Word, Excel, images · or forward to docs@your-inbox")


class DocumentsPage(QWidget):
    def __init__(self):
        super().__init__()
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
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
        flow_scroll = QScrollArea()
        flow_scroll.setWidgetResizable(True)
        flow_scroll.setFrameShape(QFrame.Shape.NoFrame)
        flow_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        flow_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        flow_scroll.setWidget(StepFlow())
        flow.body.addWidget(flow_scroll)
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
        t.setFixedHeight(48 + 52 * len(DOCUMENTS))
        for r, (name, typ, src, status, tone, conf, upd) in enumerate(DOCUMENTS):
            t.setRowHeight(r, 52)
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
