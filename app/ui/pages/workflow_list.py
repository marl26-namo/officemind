"""Workflows tab: every ``.flow`` file in the workspace, its agent, employee and status.

Workflows are read from the workspace folder. Agents and employees are still the
demo lists in app.data.sample (the online database will replace them); a flow keeps
their ids and a readable snapshot, so it shows correctly even when they are missing.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...data import sample
from ...services.flow_library import FlowLibrary
from ...services.workspace import Workspace
from ...data.integrations import CATALOG
from ..icons import node_pixmap
from ..widgets import Badge, Card, Chips, IconButton, IconLabel, label
from .logs import ElidedLabel

FILTERS = {"All": None, "Running": "running", "Active": "active",
           "Paused": "paused", "Draft": "draft", "Failed": "failed"}
STATUS_ORDER = ["running", "active", "failed", "paused", "draft"]


def _person(links: dict) -> dict:
    """Agent and employee of a flow: live record when known, else the saved snapshot."""
    agent_id, employee_id = links.get("agent_id", ""), links.get("employee_id", "")
    snapshot = links.get("agent") or {}
    emp = sample.employee(employee_id) or sample.agent_employee(agent_id)
    live = sample.agent(agent_id)
    return {
        "agent": live.get("name") or snapshot.get("name") or "",
        "employee": emp.get("name") or snapshot.get("employee") or "",
        "position": emp.get("position") or snapshot.get("position") or "",
        "department": emp.get("department") or snapshot.get("department") or "",
    }


def agent_line(links: dict) -> str:
    person = _person(links)
    if not person["employee"]:
        return "No employee mapped"
    return f"{person['employee']}  ·  {person['position']}, {person['department']}"


def agent_snapshot(agent_id: str) -> dict:
    """What to remember about an agent inside a flow file."""
    emp = sample.agent_employee(agent_id)
    return {"name": sample.agent(agent_id).get("name", ""), "employee": emp.get("name", ""),
            "position": emp.get("position", ""), "department": emp.get("department", "")}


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
    open_requested = Signal(str)       # workflow file name (without .flow)
    delete_requested = Signal(str)     # workflow file name (without .flow)
    new_requested = Signal()
    ai_requested = Signal()            # build a workflow from a sentence

    HEADS = ["Workflow", "Agent", "Employee and job", "Status", "Last run", "Runs", ""]

    def __init__(self, library: FlowLibrary | None = None):
        super().__init__()
        self.library = library
        self.org_name = "your organisation"
        self._rows: list[dict] = []
        self._ids: list[str] = []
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
        self.ai_button = IconButton("sparkles", "Build with AI", "outline", 14,
                                    "Describe the workflow and let the AI build its nodes")
        self.ai_button.clicked.connect(self.ai_requested.emit)
        head.addWidget(self.ai_button, 0, Qt.AlignmentFlag.AlignTop)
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
        self.empty = label("", "muted")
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
        for column, width in ((1, 190), (3, 100), (4, 120), (5, 70), (6, 130)):
            t.setColumnWidth(column, width)
        t.cellDoubleClicked.connect(lambda r, _c: self._open_row(r))
        return t

    def set_library(self, library: FlowLibrary | None) -> None:
        self.library = library
        self.new_button.setEnabled(library is not None)
        self.ai_button.setEnabled(library is not None)
        self.refresh()

    def _ordered(self) -> list[dict]:
        rows = self.library.summaries() if self.library else []
        return sorted(rows, key=lambda w: (STATUS_ORDER.index(w["status"]), w["name"].lower()))

    def refresh(self):
        rows = self._rows = self._ordered()
        self._ids = [w["stem"] for w in rows]
        t = self.table
        t.clearContents()
        t.setRowCount(len(rows))
        for r, wf in enumerate(rows):
            t.setRowHeight(r, 58)
            for c in range(len(self.HEADS)):
                t.setItem(r, c, QTableWidgetItem(""))
            trig = CATALOG[wf["trigger"]].name if wf["trigger"] in CATALOG else wf["trigger"]
            person = _person(wf["links"])
            text, tone = sample.WORKFLOW_STATUS[wf["status"]]
            second = wf["error"] or f"{wf['stem']}.flow" + (f"  ·  {trig}" if trig else "")
            t.setIndexWidget(t.model().index(r, 0), _two_line(wf["name"], second, wf["trigger"]))
            agent_cell = QWidget()
            ar = QHBoxLayout(agent_cell)
            ar.setContentsMargins(10, 0, 10, 0)
            ar.setSpacing(8)
            ar.addWidget(IconLabel("bot", 16, "text2"))
            ar.addWidget(ElidedLabel(person["agent"] or "Unassigned", "muted"), 1)
            t.setIndexWidget(t.model().index(r, 1), agent_cell)
            t.setIndexWidget(t.model().index(r, 2), _two_line(
                person["employee"] or "—",
                f"{person['position']}  ·  {person['department']}" if person["employee"]
                else "Assign an agent"))
            t.setIndexWidget(t.model().index(r, 3), _cell(Badge(text, tone), stretch=False))
            stats = wf.get("stats", {})
            t.setIndexWidget(t.model().index(r, 4), _cell(ElidedLabel(stats.get("last_run") or "Never", "muted")))
            t.setIndexWidget(t.model().index(r, 5), _cell(ElidedLabel(f"{stats.get('runs', 0):,}", "muted")))
            open_btn = IconButton("pen", "Edit", "ghost", 13, f"Open {wf['name']} in the editor")
            open_btn.clicked.connect(lambda _=False, stem=wf["stem"]: self.open_requested.emit(stem))
            delete_btn = IconButton("trash", "", "ghost", 14, f"Delete {wf['stem']}.flow")
            delete_btn.clicked.connect(lambda _=False, stem=wf["stem"]: self.delete_requested.emit(stem))
            actions = QWidget()
            action_row = QHBoxLayout(actions)
            action_row.setContentsMargins(6, 0, 6, 0)
            action_row.setSpacing(2)
            action_row.addWidget(open_btn)
            action_row.addWidget(delete_btn)
            t.setIndexWidget(t.model().index(r, 6), actions)
        self._update_summary()
        self._filter()

    def _update_summary(self):
        counts = {s: sum(1 for w in self._rows if w["status"] == s) for s in sample.WORKFLOW_STATUS}
        self.subtitle.setText(
            f"{len(self._rows)} workflow{'s' if len(self._rows) != 1 else ''} in {self.org_name}  ·  "
            f"{counts['running']} running  ·  {counts['active']} active  ·  "
            f"{counts['paused']} paused  ·  {counts['draft']} draft")
        for name, status in FILTERS.items():
            n = len(self._rows) if status is None else counts[status]
            self.chips.buttons[name].setText(f"{name}  {n}")

    def _filter(self):
        q = self.search.text().strip().lower()
        want = FILTERS[self.chips.current()]
        shown = 0
        for r, wf in enumerate(self._rows):
            person = _person(wf["links"])
            haystack = " ".join([wf["name"], wf["stem"], person["agent"], person["employee"],
                                 person["position"]]).lower()
            ok = (want is None or wf["status"] == want) and q in haystack
            self.table.setRowHidden(r, not ok)
            shown += ok
        self.table.setVisible(shown > 0)
        self.empty.setText(
            "No workflows match. Clear the search or pick another status." if self._rows else
            "No workflows yet. Choose New workflow to create your first .flow file.")
        self.empty.setVisible(shown == 0)

    def _open_row(self, r: int):
        if 0 <= r < len(self._ids):
            self.open_requested.emit(self._ids[r])

    def set_organisation(self, name: str):
        self.org_name = name
        self._update_summary()


class NewWorkflowDialog(QDialog):
    """Name the workflow, choose its agent (and so its employee and job), choose a trigger."""

    def __init__(self, org_name: str, library: FlowLibrary | None = None, parent=None):
        super().__init__(parent)
        self.library = library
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
        self.file_hint = label("", "caption", True)
        root.addWidget(self.file_hint)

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
            busy = [w["name"] for w in (self.library.summaries() if self.library else [])
                    if w["links"].get("agent_id") == agent_id]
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
        taken = bool(name) and self.library is not None and self.library.name_taken(name)
        self.error.setText("A workflow with this name already exists." if taken else "")
        self.file_hint.setText(f"Saved as workflows/{Workspace.stem_for(name)}.flow" if name and not taken else "")
        self.error.setVisible(taken)
        self.create.setEnabled(bool(name) and not taken and bool(self.agent.currentData()))

    def result_data(self) -> dict:
        return {"name": self.name.text().strip(), "agent_id": self.agent.currentData(),
                "trigger": self.trigger.currentData()}
