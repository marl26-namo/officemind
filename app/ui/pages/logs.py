"""Execution log: filterable run table with a step-by-step detail panel."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QScrollArea, QTableWidget, QTableWidgetItem, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ..icons import node_pixmap
from ...data.integrations import CATALOG
from ...data.sample import EXECUTIONS, STEP_NAMES
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, IconLabel, PageHeader, label

TONES = {"success": ("Success", "ok"), "error": ("Failed", "err"),
         "running": ("Running", "warn"), "waiting": ("Waiting", "info")}


class ElidedLabel(QLabel):
    def __init__(self, text: str, role: str):
        super().__init__(text)
        self.full_text = text
        self.setProperty("role", role)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setToolTip(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        metrics = QFontMetrics(self.font())
        width = self.contentsRect().width()
        if metrics.horizontalAdvance(self.full_text) <= width:
            self.setText(self.full_text)
            return
        marker = "..."
        marker_width = metrics.horizontalAdvance(marker)
        available = max(0, width - marker_width)
        low, high = 0, len(self.full_text)
        while low < high:
            middle = (low + high + 1) // 2
            if metrics.horizontalAdvance(self.full_text[:middle]) <= available:
                low = middle
            else:
                high = middle - 1
        self.setText(self.full_text[:low].rstrip() + marker)


class LogsPage(QWidget):
    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 28, 32, 24)
        PageMargins(self, root)
        root.setSpacing(16)
        head = PageHeader("Executions", "Every run across all workflows, with step-by-step detail.")
        head.add_action(IconButton("download", "Export", "", 14))
        head.add_action(IconButton("refresh", "Refresh", "", 14))
        root.addWidget(head)

        bar = QHBoxLayout()
        self.filter_bar = bar
        bar.setSpacing(12)
        self.search = QLineEdit(placeholderText="Search workflow or run id…")
        self.search.setMinimumWidth(140)
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search)
        self.chips = Chips(["All", "Success", "Failed", "Running", "Waiting"], "All")
        self.chips.changed.connect(lambda _: self._filter())
        bar.addWidget(self.chips)
        bar.addStretch()
        root.addLayout(bar)

        row = QHBoxLayout()
        self.row_layout = row
        row.setSpacing(16)
        card = Card(0, 0)
        self.table = self._build_table()
        card.body.addWidget(self.table)
        row.addWidget(card, 1)

        self.detail = Card(18, 10)
        self.detail.setMinimumWidth(240)
        self.d_title = label("", "h2")
        self.d_meta = label("", "caption")
        self.d_badge = Badge("", "ok")
        top = QHBoxLayout()
        c = QVBoxLayout()
        c.setSpacing(2)
        c.addWidget(self.d_title)
        c.addWidget(self.d_meta)
        top.addLayout(c, 1)
        top.addWidget(self.d_badge, 0, Qt.AlignmentFlag.AlignTop)
        self.detail.body.addLayout(top)
        self.detail.body.addWidget(label("STEPS", "section"))
        self.steps = QVBoxLayout()
        self.steps.setSpacing(4)
        self.detail.body.addLayout(self.steps)
        self.detail.body.addStretch()
        row.addWidget(self.detail)
        root.addLayout(row, 1)

        self.table.currentCellChanged.connect(lambda r, *_: self._show(r))
        self.table.selectRow(0)
        self._show(0)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.content_scroll = scroll

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self):
        compact = self.width() < 960
        self.row_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if compact
            else QBoxLayout.Direction.LeftToRight)
        self.detail.setMinimumWidth(0 if compact else 240)
        self.detail.setMaximumWidth(16777215 if compact else 340)
        self.filter_bar.setDirection(
            QBoxLayout.Direction.TopToBottom if self.width() < 820
            else QBoxLayout.Direction.LeftToRight)
        self.search.setFixedWidth(
            max(140, min(280, self.width() - 760 if not compact else self.width() - 80)))
        if compact:
            for column, width in ((0, 76), (2, 38), (3, 92), (4, 62), (5, 64)):
                self.table.setColumnWidth(column, width)
        else:
            for column, width in ((0, 88), (2, 128), (3, 128), (4, 82), (5, 74)):
                self.table.setColumnWidth(column, width)

    def _build_table(self) -> QTableWidget:
        heads = ["Status", "Workflow", "Trigger", "Started", "Duration", "Run"]
        t = QTableWidget(len(EXECUTIONS), len(heads))
        t.setHorizontalHeaderLabels(heads)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h = t.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (0, 2, 3, 4, 5):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        for column, width in ((0, 88), (2, 128), (3, 128), (4, 82), (5, 74)):
            t.setColumnWidth(column, width)
        h.setHighlightSections(False)
        for r, (rid, wf, trig, status, started, dur, _n) in enumerate(EXECUTIONS):
            t.setRowHeight(r, 54)
            for c in range(len(heads)):
                t.setItem(r, c, QTableWidgetItem(""))
            text, tone = TONES[status]
            t.setIndexWidget(t.model().index(r, 0), self._cell(self._status_text(text, tone)))
            t.setIndexWidget(t.model().index(r, 1), self._cell(ElidedLabel(wf, "h3")))
            t.setIndexWidget(t.model().index(r, 2), self._trigger(trig))
            t.setIndexWidget(t.model().index(r, 3), self._cell(ElidedLabel(started, "muted")))
            t.setIndexWidget(t.model().index(r, 4), self._cell(ElidedLabel(dur, "muted")))
            t.setIndexWidget(t.model().index(r, 5), self._cell(ElidedLabel(rid, "caption")))
        return t

    @staticmethod
    def _status_text(text: str, tone: str) -> QLabel:
        status = label(text)
        status.setProperty("executionStatus", tone)
        status.setToolTip(text)
        return status

    @staticmethod
    def _cell(w: QWidget) -> QWidget:
        host = QWidget()
        r = QHBoxLayout(host)
        r.setContentsMargins(10, 0, 10, 0)
        r.addWidget(w, 1)
        return host

    @staticmethod
    def _trigger(key: str) -> QWidget:
        host = QWidget()
        r = QHBoxLayout(host)
        r.setContentsMargins(10, 0, 10, 0)
        r.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(node_pixmap(key, 22))
        ic.setFixedSize(22, 22)
        r.addWidget(ic)
        r.addWidget(ElidedLabel(CATALOG[key].name, "muted"), 1)
        return host

    def _filter(self):
        q, f = self.search.text().strip().lower(), self.chips.current()
        want = {"All": None, "Success": "success", "Failed": "error", "Running": "running", "Waiting": "waiting"}[f]
        for r, ex in enumerate(EXECUTIONS):
            ok = (want is None or ex[3] == want) and (q in ex[1].lower() or q in ex[0].lower())
            self.table.setRowHidden(r, not ok)

    def _show(self, r: int):
        if r < 0:
            return
        if r >= len(EXECUTIONS):          # fresh project: nothing has run yet
            self.d_title.setText("No executions yet")
            self.d_meta.setText("Runs appear here after a workflow has been executed.")
            self.d_badge.setVisible(False)
            return
        self.d_badge.setVisible(True)
        rid, wf, _t, status, started, dur, n = EXECUTIONS[r]
        text, tone = TONES[status]
        self.d_title.setText(wf)
        self.d_meta.setText(f"{rid} · {started} · {dur}")
        self.d_badge.set_tone(tone, text)
        while self.steps.count():
            w = self.steps.takeAt(0).widget()
            if w:
                w.deleteLater()
        fail_at = 3 if status == "error" else None
        for i in range(min(n, len(STEP_NAMES))):
            key, name = STEP_NAMES[i]
            if fail_at is not None and i > fail_at:
                state = "skipped"
            elif fail_at == i:
                state = "error"
            elif status == "running" and i >= n - 2:
                state = "running" if i == n - 2 else "pending"
            elif status == "waiting" and i >= 3:
                state = "waiting" if i == 3 else "pending"
            else:
                state = "ok"
            self.steps.addWidget(self._step(key, name, state, 120 + i * 90))

    @staticmethod
    def _step(key: str, name: str, state: str, ms: int) -> QWidget:
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(0, 5, 0, 5)
        r.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(node_pixmap(key, 26))
        ic.setFixedSize(26, 26)
        r.addWidget(ic)
        r.addWidget(label(name, "h3"), 1)
        if state == "ok":
            r.addWidget(label(f"{ms} ms", "caption"))
            r.addWidget(IconLabel("tick", 16, "ok"))
        elif state == "error":
            r.addWidget(Badge("Error", "err"))
        elif state == "running":
            r.addWidget(Badge("Running", "warn"))
        elif state == "waiting":
            r.addWidget(Badge("Waiting", "info"))
        else:
            r.addWidget(label("—", "caption"))
        return w
