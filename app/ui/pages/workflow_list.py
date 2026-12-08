"""Workflows tab: every workflow in the organisation, its agent, employee and status.

UI only. Data comes from the in-memory lists in app.data.sample.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...data import sample
from ...data.integrations import CATALOG
from ..icons import node_pixmap
from ..widgets import Badge, Card, Chips, IconButton, IconLabel, label
from .logs import ElidedLabel

FILTERS = {"All": None, "Running": "running", "Active": "active",
           "Paused": "paused", "Draft": "draft", "Failed": "failed"}
STATUS_ORDER = ["running", "active", "failed", "paused", "draft"]


def agent_line(agent_id: str) -> str:
    emp = sample.agent_employee(agent_id)
    if not emp:
        return "No employee mapped"
    return f"{emp['name']}  ·  {emp['position']}, {emp['department']}"


def _two_line(top: str, bottom: str, icon_key: str | None = None) -> QWidget:
    host = QWidget()
    row = QHBoxLayout(host)
    row.setContentsMargins(10, 0, 10, 0)
    row.setSpacing(10)
    if icon_key:
        ic = QLabel()
        ic.setPixmap(node_pixmap(icon_key, 24))
        ic.setFixedSize(24, 24)
        row.addWidget(ic)
    col = QVBoxLayout()
    col.setSpacing(1)
    col.addWidget(ElidedLabel(top, "h3"))
    col.addWidget(ElidedLabel(bottom, "caption"))
    row.addLayout(col, 1)
    return host


def _cell(w: QWidget, stretch: bool = True) -> QWidget:
    host = QWidget()
    row = QHBoxLayout(host)
    row.setContentsMargins(10, 0, 10, 0)
    row.addWidget(w, 1 if stretch else 0)
    if not stretch:
        row.addStretch()
    return host


class WorkflowListView(QWidget):
    open_requested = Signal(str)       # workflow id
    new_requested = Signal()

    HEADS = ["Workflow", "Agent", "Employee and job", "Status", "Last run", "Runs", ""]

    def __init__(self):
        super().__init__()
        self.org_name = "your organisation"
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = label("All workflows", "h2")
        self.subtitle = label("", "caption", True)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)
        self.new_button = IconButton("plus", "New workflow", "primary", 14)
        self.new_button.clicked.connect(self.new_requested.emit)
        head.addWidget(self.new_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.search = QLineEdit(placeholderText="Search workflow, agent or employee…")
        self.search.setMaximumWidth(300)
        self.search.textChanged.connect(lambda _: self._filter())
        bar.addWidget(self.search)
        self.chips = Chips(list(FILTERS), "All")
        self.chips.changed.connect(lambda _: self._filter())
        bar.addWidget(self.chips)
        bar.addStretch()
        root.addLayout(bar)

        card = Card(0, 0)
        self.table = self._build_table()
        card.body.addWidget(self.table)
        self.empty = label("No workflows match. Clear the search or pick another status.", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(0, 24, 0, 24)
        self.empty.hide()
        card.body.addWidget(self.empty)
        root.addWidget(card, 1)
        self.refresh()

    # ------------------------------------------------------------ table
    def _build_table(self) -> QTableWidget:
        t = QTableWidget(0, len(self.HEADS))
        t.setHorizontalHeaderLabels(self.HEADS)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h = t.horizontalHeader()
        h.setHighlightSections(False)
        for c in range(len(self.HEADS)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 190), (3, 100), (4, 120), (5, 70), (6, 90)):
            t.setColumnWidth(column, width)
        t.cellDoubleClicked.connect(lambda r, _c: self._open_row(r))
        return t

    def _ordered(self) -> list[dict]:
        return sorted(sample.WORKFLOWS, key=lambda w: (STATUS_ORDER.index(w["status"]), w["name"].lower()))

    def refresh(self):
        rows = self._ordered()
        self._ids = [w["id"] for w in rows]
        t = self.table
        t.clearContents()
        t.setRowCount(len(rows))
        for r, wf in enumerate(rows):
            t.setRowHeight(r, 58)
            for c in range(len(self.HEADS)):
                t.setItem(r, c, QTableWidgetItem(""))
            trig = CATALOG[wf["trigger"]].name if wf["trigger"] in CATALOG else wf["trigger"]
            agent = sample.agent(wf["agent_id"])
            emp = sample.agent_employee(wf["agent_id"])
            text, tone = sample.WORKFLOW_STATUS[wf["status"]]
            t.setIndexWidget(t.model().index(r, 0), _two_line(wf["name"], trig, wf["trigger"]))
            agent_cell = QWidget()
            ar = QHBoxLayout(agent_cell)
            ar.setContentsMargins(10, 0, 10, 0)
            ar.setSpacing(8)
            ar.addWidget(IconLabel("bot", 16, "text2"))
            ar.addWidget(ElidedLabel(agent.get("name", "Unassigned"), "muted"), 1)
            t.setIndexWidget(t.model().index(r, 1), agent_cell)
            t.setIndexWidget(t.model().index(r, 2), _two_line(
                emp.get("name", "—"),
                f"{emp['position']}  ·  {emp['department']}" if emp else "Assign an agent"))
            t.setIndexWidget(t.model().index(r, 3), _cell(Badge(text, tone), stretch=False))
            t.setIndexWidget(t.model().index(r, 4), _cell(ElidedLabel(wf["last_run"], "muted")))
            t.setIndexWidget(t.model().index(r, 5), _cell(ElidedLabel(f"{wf['runs']:,}", "muted")))
            open_btn = IconButton("pen", "Edit", "ghost", 13, f"Open {wf['name']} in the editor")
            open_btn.clicked.connect(lambda _=False, wid=wf["id"]: self.open_requested.emit(wid))
            t.setIndexWidget(t.model().index(r, 6), _cell(open_btn, stretch=False))
        self._update_summary()
        self._filter()

    def _update_summary(self):
        counts = {s: sum(1 for w in sample.WORKFLOWS if w["status"] == s) for s in sample.WORKFLOW_STATUS}
        self.subtitle.setText(
            f"{len(sample.WORKFLOWS)} workflows in {self.org_name}  ·  {counts['running']} running  ·  "
            f"{counts['active']} active  ·  {counts['paused']} paused  ·  {counts['draft']} draft")
        for name, status in FILTERS.items():
            n = len(sample.WORKFLOWS) if status is None else counts[status]
            self.chips.buttons[name].setText(f"{name}  {n}")

    def _filter(self):
        q = self.search.text().strip().lower()
        want = FILTERS[self.chips.current()]
        shown = 0
        by_id = {w["id"]: w for w in sample.WORKFLOWS}
        for r, wid in enumerate(self._ids):
            wf = by_id[wid]
            haystack = " ".join([wf["name"], sample.agent(wf["agent_id"]).get("name", ""),
                                 agent_line(wf["agent_id"])]).lower()
            ok = (want is None or wf["status"] == want) and q in haystack
            self.table.setRowHidden(r, not ok)
            shown += ok
        self.table.setVisible(shown > 0)
        self.empty.setVisible(shown == 0)

    def _open_row(self, r: int):
        if 0 <= r < len(self._ids):
            self.open_requested.emit(self._ids[r])

    def set_organisation(self, name: str):
        self.org_name = name
        self._update_summary()


class NewWorkflowDialog(QDialog):
    """Name the workflow, choose its agent (and so its employee and job), choose a trigger."""

    def __init__(self, org_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New workflow")
        self.setMinimumWidth(460)
        self.wants_agents_page = False
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)
        root.addWidget(label("New workflow", "h2"))
        root.addWidget(label(
            f"Each workflow runs as one agent. The agent acts for its employee, so work follows "
            f"that job's place in {org_name}'s structure.", "caption", True))

        if not sample.AGENTS:
            root.addSpacing(8)
            root.addWidget(label("There are no agents yet. Create an agent for a job in your "
                                 "organisation first, then come back to build its workflow.", "muted", True))
            row = QHBoxLayout()
            row.addStretch()
            cancel = IconButton("", "Cancel")
            cancel.clicked.connect(self.reject)
            go = IconButton("users", "Go to AI Agents", "primary", 14)
            go.clicked.connect(self._go_agents)
            row.addWidget(cancel)
            row.addWidget(go)
            root.addLayout(row)
            return

        root.addSpacing(4)
        root.addWidget(label("Workflow name", "fieldLabel"))
        self.name = QLineEdit(placeholderText="e.g. Purchase order approval")
        self.name.textChanged.connect(self._validate)
        root.addWidget(self.name)

        root.addWidget(label("Agent", "fieldLabel"))
        self.agent = QComboBox()
        self.agent.addItem("Choose an agent", "")
        for a in sample.AGENTS:
            emp = sample.employee(a["employee_id"])
            self.agent.addItem(f"{a['name']}  —  {emp.get('position', '')}", a["id"])
        self.agent.currentIndexChanged.connect(self._agent_changed)
        root.addWidget(self.agent)

        self.emp_card = Card(14, 4)
        self.emp_name = label("", "h3")
        self.emp_job = label("", "caption", True)
        self.emp_reports = label("", "caption", True)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(IconLabel("users", 16, "text2"))
        top.addWidget(self.emp_name, 1)
        self.emp_card.body.addLayout(top)
        self.emp_card.body.addWidget(self.emp_job)
        self.emp_card.body.addWidget(self.emp_reports)
        self.emp_card.hide()
        root.addWidget(self.emp_card)

        root.addWidget(label("Starts", "fieldLabel"))
        self.trigger = QComboBox()
        for key, text in sample.WORKFLOW_TRIGGERS:
            self.trigger.addItem(text, key)
        root.addWidget(self.trigger)

        self.error = label("", "error", True)
        self.error.hide()
        root.addWidget(self.error)

        root.addSpacing(6)
        row = QHBoxLayout()
        row.addStretch()
        cancel = IconButton("", "Cancel")
        cancel.clicked.connect(self.reject)
        self.create = IconButton("plus", "Create workflow", "primary", 14)
        self.create.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.create)
        root.addLayout(row)
        self._validate()

    def _go_agents(self):
        self.wants_agents_page = True
        self.reject()

    def _agent_changed(self, _index: int):
        agent_id = self.agent.currentData()
        emp = sample.agent_employee(agent_id) if agent_id else {}
        self.emp_card.setVisible(bool(emp))
        if emp:
            boss = sample.employee(emp.get("manager_id", ""))
            busy = [w["name"] for w in sample.WORKFLOWS if w["agent_id"] == agent_id]
            self.emp_name.setText(emp["name"])
            self.emp_job.setText(f"{emp['position']}  ·  {emp['department']}")
            reports = f"Reports to {boss['name']}, {boss['position']}" if boss else "Top of the department"
            if busy:
                reports += f"  ·  also runs {len(busy)} other workflow{'s' if len(busy) > 1 else ''}"
            self.emp_reports.setText(reports)
        self._validate()
        self.adjustSize()

    def _validate(self):
        name = self.name.text().strip()
        taken = any(w["name"].lower() == name.lower() for w in sample.WORKFLOWS)
        self.error.setText("A workflow with this name already exists." if taken else "")
        self.error.setVisible(taken)
        self.create.setEnabled(bool(name) and not taken and bool(self.agent.currentData()))

    def result_data(self) -> dict:
        return {"name": self.name.text().strip(), "agent_id": self.agent.currentData(),
                "trigger": self.trigger.currentData()}
