"""Overview dashboard: KPIs, execution chart, category split, recent runs, approvals."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..icons import node_pixmap
from ...data.sample import APPROVALS, CHART_DATA, CHART_DAYS, EXECUTIONS
from ..responsive import PageMargins
from ..widgets import (
    Badge, BarChart, Card, Chips, DonutChart, IconButton, PageHeader, StatCard,
    divider, label, legend_row, scrolled, section_title,
)
from PySide6.QtWidgets import QLabel

STATUS_TONE = {"success": ("Success", "ok"), "error": ("Failed", "err"),
               "running": ("Running", "warn"), "waiting": ("Waiting", "info")}


class DashboardPage(QWidget):
    def __init__(self):
        super().__init__()
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(20)

        head = PageHeader("Good evening, Alex",
                          "Your automations ran 1,284 times this week and saved about 31 hours.")
        head.add_action(Chips(["24h", "7d", "14d", "30d"], "14d"))
        head.add_action(IconButton("plus", "New workflow", "primary", 14))
        col.addWidget(head)

        stats = QHBoxLayout()
        stats.setSpacing(16)
        for args in [
            ("Active workflows", "24", "+3", True, "workflow", [4, 5, 5, 6, 8, 9, 9, 11]),
            ("Executions", "1,284", "+12.4%", True, "bolt", [30, 42, 40, 55, 52, 68, 74, 90]),
            ("Success rate", "97.6%", "+0.8%", True, "check", [93, 94, 96, 95, 97, 97, 98, 98]),
            ("Time saved", "31 h", "-2.1%", False, "clock", [9, 8, 10, 9, 8, 8, 7, 7]),
        ]:
            stats.addWidget(StatCard(*args))
        col.addLayout(stats)

        mid = QHBoxLayout()
        mid.setSpacing(16)
        c1 = Card()
        c1.body.addWidget(section_title("Executions", "Successful vs. failed runs per day"))
        c1.body.addWidget(BarChart(CHART_DATA, CHART_DAYS))
        lg = QHBoxLayout()
        lg.setSpacing(18)
        lg.addWidget(legend_row("accent", "Succeeded"))
        lg.addWidget(legend_row("err", "Failed"))
        lg.addStretch()
        c1.body.addLayout(lg)
        mid.addWidget(c1, 2)

        c2 = Card()
        c2.body.addWidget(section_title("By area", "Share of all executions"))
        parts = [("Documents", 38, "accent"), ("Email", 27, "info"), ("Finance", 21, "ok"), ("Messaging", 14, "violet")]
        c2.body.addWidget(DonutChart(parts, "1,284", "executions"))
        for name, v, color in parts:
            c2.body.addWidget(legend_row(color, name, f"{v}%"))
        mid.addWidget(c2, 1)
        col.addLayout(mid)

        low = QHBoxLayout()
        low.setSpacing(16)
        c3 = Card()
        top = QHBoxLayout()
        top.addWidget(section_title("Recent executions"))
        top.addStretch()
        top.addWidget(IconButton("", "View all", "ghost"))
        c3.body.addLayout(top)
        for ex in EXECUTIONS[:6]:
            c3.body.addWidget(self._exec_row(ex))
        low.addWidget(c3, 3)

        c4 = Card()
        top = QHBoxLayout()
        top.addWidget(section_title("Needs your approval", f"{len(APPROVALS)} waiting"))
        top.addStretch()
        c4.body.addLayout(top)
        for ap in APPROVALS[:4]:
            c4.body.addWidget(self._approval_row(ap))
        c4.body.addStretch()
        low.addWidget(c4, 2)
        col.addLayout(low)
        col.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scrolled(inner))

    def _exec_row(self, ex) -> QWidget:
        _id, wf, trig, status, started, dur, _steps = ex
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(0, 6, 0, 6)
        r.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(node_pixmap(trig, 30))
        ic.setFixedSize(30, 30)
        r.addWidget(ic)
        c = QVBoxLayout()
        c.setSpacing(1)
        c.addWidget(label(wf, "h3"))
        c.addWidget(label(f"{_id} · {started}", "caption"))
        r.addLayout(c, 1)
        r.addWidget(label(dur, "muted"))
        text, tone = STATUS_TONE[status]
        b = Badge(text, tone)
        b.setFixedWidth(72)
        r.addWidget(b)
        return w

    def _approval_row(self, ap) -> QWidget:
        _id, title, who, _wf, amount, src, due, _note = ap
        w = QWidget()
        r = QHBoxLayout(w)
        r.setContentsMargins(0, 6, 0, 6)
        r.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(node_pixmap(src, 30))
        ic.setFixedSize(30, 30)
        r.addWidget(ic)
        c = QVBoxLayout()
        c.setSpacing(1)
        t = label(title, "h3")
        c.addWidget(t)
        c.addWidget(label(f"{who} · {due}", "caption"))
        r.addLayout(c, 1)
        r.addWidget(Badge(amount, "neutral"))
        return w
