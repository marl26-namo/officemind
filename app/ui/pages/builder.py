"""Workflow builder: canvas, floating tools, node picker, logs strip, simulated run."""
from datetime import datetime

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from ..canvas import NODE, NodeItem, WorkflowScene, WorkflowView
from ..icons import node_pixmap
from ...data import sample
from ...data.integrations import CATALOG, CATEGORIES, DYNAMIC_CATEGORIES
from ..integration_hub import get_hub
from ..theme import theme
from ..widgets import (
    Chips, FadeStackedWidget, IconButton, IconLabel, Toggle, label, divider,
)
from .workflow_list import NewWorkflowDialog, WorkflowListView, agent_line

TABS = ["Workflows", "Editor"]


class BuilderPage(QWidget):
    open_agents_requested = Signal()

    def __init__(self):
        super().__init__()
        self.org_name = "Organisation"
        self.current_id: str | None = None
        self._status_before_run: str | None = None
        self.scene = WorkflowScene()
        self.view = WorkflowView(self.scene)
        self._picker_anchor: tuple[NodeItem, int] | None = None
        self.scene.node_picker_requested.connect(self._open_picker_for_port)
        self._queue: list[NodeItem] = []
        self._current: NodeItem | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(750)
        self._timer.timeout.connect(self._step)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_subbar())

        self.stack = FadeStackedWidget()
        self.list_view = WorkflowListView()
        self.list_view.open_requested.connect(self.open_workflow)
        self.list_view.new_requested.connect(self.new_workflow)
        self.stack.addWidget(self.list_view)
        self.stack.addWidget(self._build_editor())
        root.addWidget(self.stack, 1)

        self.hub = get_hub()
        self.hub.changed.connect(self._integrations_changed)
        self.scene.selectionChanged.connect(lambda: None)
        theme.changed.connect(lambda _: self.scene.update())
        self.view.resized.connect(self._place_overlays)

    # ------------------------------------------------------------ layout
    def _build_subbar(self) -> QFrame:
        bar = QFrame(objectName="SubBar")
        self.subbar = bar
        bar.setFixedHeight(theme.px(56, 50))
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(10)
        row.addWidget(IconLabel("folder", 16, "text3"))
        self.org_label = label(self.org_name, "muted")
        row.addWidget(self.org_label)
        row.addWidget(label("/", "caption"))
        self.title_label = label("Workflows", "h2")
        row.addWidget(self.title_label)
        self.tag_button = IconButton("tag", "Add tag", "ghost", 14)
        row.addWidget(self.tag_button)
        row.addStretch()
        self.tabs = Chips(TABS, "Workflows", variant="tab")
        self.tabs.changed.connect(self._tab_changed)
        row.addWidget(self.tabs)
        row.addStretch()

        # Actions for the opened workflow (hidden on the Workflows tab)
        self.wf_actions = QWidget()
        actions = QHBoxLayout(self.wf_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(10)
        self.active_label = label("Active", "muted")
        actions.addWidget(self.active_label)
        self.active_toggle = Toggle(True)
        self.active_toggle.toggled.connect(self._active_toggled)
        actions.addWidget(self.active_toggle)
        actions.addSpacing(6)
        actions.addWidget(IconButton("refresh", "", "icon", 18, "Version history"))
        save = IconButton("", "Save")
        save.clicked.connect(self._save)
        actions.addWidget(save)
        self.run_button = IconButton("play", "Run workflow", "primary", 14)
        self.run_button.clicked.connect(self.run)
        actions.addWidget(self.run_button)
        row.addWidget(self.wf_actions)
        self._sync_chrome("Workflows")
        return bar

    def _build_editor(self) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.view, 1)
        self.picker = self._build_picker()
        self.picker.hide()
        body.addWidget(self.picker)
        col.addLayout(body, 1)
        col.addWidget(self._build_logs())

        # floating zoom bar (bottom-left) and tool column (top-right)
        self.zoom_bar = QFrame(self.view, objectName="FloatBar")
        zl = QHBoxLayout(self.zoom_bar)
        zl.setContentsMargins(6, 6, 6, 6)
        zl.setSpacing(2)
        for name, tip, fn in [("fit", "Fit view", self.view.fit_graph),
                              ("zoom-in", "Zoom in", lambda: self.view.zoom(1.2)),
                              ("zoom-out", "Zoom out", lambda: self.view.zoom(1 / 1.2)),
                              ("wand", "Tidy up", self._tidy)]:
            b = IconButton(name, "", "icon", 18, tip)
            b.setFixedSize(34, 34)
            b.clicked.connect(fn)
            zl.addWidget(b)
        self.agent_panel = self._build_agent_panel()
        self.tool_bar = QFrame(self.view, objectName="FloatBar")
        tl = QVBoxLayout(self.tool_bar)
        tl.setContentsMargins(6, 6, 6, 6)
        tl.setSpacing(2)
        for name, tip, fn in [("plus", "Add node", self.toggle_picker),
                              ("search", "Search nodes", self.toggle_picker),
                              ("note", "Add sticky note", lambda: None),
                              ("sparkles", "Build with AI", lambda: None)]:
            b = IconButton(name, "", "icon", 18, tip)
            b.setFixedSize(34, 34)
            b.clicked.connect(fn)
            tl.addWidget(b)
        return w

    def _build_agent_panel(self) -> QFrame:
        """Top-left card on the canvas: which agent (and employee) runs this workflow."""
        panel = QFrame(self.view, objectName="FloatBar")
        panel.setFixedWidth(300)
        col = QVBoxLayout(panel)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(IconLabel("bot", 16, "text2"))
        head.addWidget(label("Runs as agent", "h3"), 1)
        col.addLayout(head)
        self.agent_combo = QComboBox()
        for a in sample.AGENTS:
            self.agent_combo.addItem(a["name"], a["id"])
        self.agent_combo.activated.connect(self._agent_changed)
        col.addWidget(self.agent_combo)
        self.agent_employee = label("", "caption", True)
        col.addWidget(self.agent_employee)
        return panel

    def _place_overlays(self):
        self.zoom_bar.adjustSize()
        self.tool_bar.adjustSize()
        self.agent_panel.adjustSize()
        self.zoom_bar.move(16, self.view.height() - self.zoom_bar.height() - 16)
        self.tool_bar.move(self.view.width() - self.tool_bar.width() - 16, 16)
        self.agent_panel.move(16, 16)
        self.zoom_bar.raise_()
        self.tool_bar.raise_()
        self.agent_panel.raise_()

    def _build_picker(self) -> QFrame:
        panel = QFrame(objectName="SidePanel")
        panel.setFixedWidth(340)
        col = QVBoxLayout(panel)
        col.setContentsMargins(18, 18, 18, 8)
        col.setSpacing(10)
        head = QHBoxLayout()
        t = QVBoxLayout()
        t.setSpacing(2)
        t.addWidget(label("What happens next?", "h2"))
        t.addWidget(label("Pick a step to add to your workflow", "caption"))
        head.addLayout(t, 1)
        close = IconButton("x", "", "icon", 16, "Close")
        close.setFixedSize(30, 30)
        close.clicked.connect(self.toggle_picker)
        head.addWidget(close)
        col.addLayout(head)
        self.search = QLineEdit(placeholderText="Search apps and nodes…")
        self.search.textChanged.connect(self._filter_picker)
        col.addWidget(self.search)
        self.plist = QListWidget()
        self.plist.setIconSize(QSize(30, 30))
        self.plist.itemClicked.connect(self._picker_clicked)
        col.addWidget(self.plist, 1)
        self._fill_picker()
        return panel

    def _fill_picker(self):
        self.plist.clear()
        for cat in CATEGORIES + DYNAMIC_CATEGORIES:
            items = [it for it in CATALOG.values() if it.category == cat]
            if not items:
                continue
            title = {"Core": "Core nodes", "Plugins": "Your plugins",
                     "Custom": "Your integrations"}.get(cat, cat)
            header = QListWidgetItem(title.upper())
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            header.setData(Qt.ItemDataRole.UserRole + 1, "header")
            self.plist.addItem(header)
            for it in items:
                # Installed plugins and custom integrations list one row per action
                # so the node says what it does (for example "Gmail  ·  Send email").
                choices = it.actions if it.dynamic and it.actions else (None,)
                for action in choices:
                    title_text = f"{it.name}  ·  {action}" if action else it.name
                    row = QListWidgetItem(QIcon(node_pixmap(it.key, 30)), f"{title_text}\n{it.desc}")
                    row.setData(Qt.ItemDataRole.UserRole, it.key)
                    row.setData(Qt.ItemDataRole.UserRole + 2, action or "")
                    row.setSizeHint(QSize(0, 52))
                    self.plist.addItem(row)
        self._filter_picker(self.search.text() if hasattr(self, "search") else "")

    def _integrations_changed(self):
        """A plugin or custom integration was added, changed or removed."""
        stale = [n for n in self.scene.nodes() if n.key not in CATALOG]
        if stale:
            self.scene.clearSelection()
            for node in stale:
                node.setSelected(True)
            self.scene.delete_selected()
            self.log(f"Removed {len(stale)} step(s) whose integration was removed")
        else:
            self.log("Integrations updated")
        self._fill_picker()

    def _filter_picker(self, text: str):
        q = text.strip().lower()
        for i in range(self.plist.count()):
            it = self.plist.item(i)
            if it.data(Qt.ItemDataRole.UserRole + 1) == "header":
                it.setHidden(bool(q))
            else:
                it.setHidden(q not in it.text().lower())

    def _picker_clicked(self, item: QListWidgetItem):
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        action = item.data(Qt.ItemDataRole.UserRole + 2) or ""
        anchor = self._picker_anchor
        connection_failed = False
        if (anchor is not None and anchor[0] in self.scene.nodes()
                and 0 <= anchor[1] < len(anchor[0].out_ports)):
            source, out_index = anchor
            port_y = source.out_ports[out_index].pos().y()
            node = self.scene.add_node(
                key, source.pos() + QPointF(190, port_y - NODE / 2), subtitle=action)
            connection_failed = self.scene.connect_nodes(
                source, node, out_index) is None
        else:
            selected = [
                i for i in self.scene.selectedItems() if isinstance(i, NodeItem)
            ]
            if selected and selected[0].out_ports:
                source = selected[0]
                node = self.scene.add_node(key, source.pos() + QPointF(190, 0), subtitle=action)
                connection_failed = self.scene.connect_nodes(source, node) is None
            else:
                c = self.view.mapToScene(self.view.viewport().rect().center())
                node = self.scene.add_node(key, c - QPointF(NODE / 2, NODE / 2), subtitle=action)
        self._picker_anchor = None
        self.scene.clearSelection()
        node.setSelected(True)
        message = f"Added {node.name}"
        if connection_failed:
            message += " without a connection"
        self.log(message)

    def _open_picker_for_port(self, node: NodeItem, out_index: int):
        self._picker_anchor = (node, out_index)
        self.picker.show()
        self.search.setFocus()

    def toggle_picker(self):
        self._picker_anchor = None
        self.picker.setVisible(not self.picker.isVisible())
        if self.picker.isVisible():
            self.search.setFocus()

    def _build_logs(self) -> QFrame:
        strip = QFrame(objectName="LogStrip")
        col = QVBoxLayout(strip)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 6, 12, 6)
        head.addWidget(IconLabel("list", 16, "text2"))
        head.addWidget(label("Logs", "h3"))
        self.log_count = label("0 entries", "caption")
        head.addWidget(self.log_count)
        head.addStretch()
        self.log_toggle = IconButton("chevron-down", "", "icon", 16, "Toggle logs")
        self.log_toggle.setFixedSize(30, 30)
        self.log_toggle.clicked.connect(self._toggle_logs)
        head.addWidget(self.log_toggle)
        col.addLayout(head)
        self.log_view = QPlainTextEdit(objectName="LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(150)
        self.log_view.hide()
        col.addWidget(self.log_view)
        self._log_n = 0
        return strip

    def _toggle_logs(self):
        show = not self.log_view.isVisible()
        self.log_view.setVisible(show)
        self.log_toggle.icon_name = "chevron-down" if show else "chevron-down"
        self.log_toggle.refresh_theme()

    def log(self, msg: str):
        self._log_n += 1
        self.log_count.setText(f"{self._log_n} entries")
        self.log_view.appendPlainText(f"{datetime.now():%H:%M:%S}   {msg}")

    # ------------------------------------------------------------ graph
    # ------------------------------------------------------------ workflows
    def _workflow(self, wid: str | None) -> dict | None:
        return next((w for w in sample.WORKFLOWS if w["id"] == wid), None)

    def _tab_changed(self, tab: str):
        if tab != "Workflows" and self.current_id is None and sample.WORKFLOWS:
            first = self.list_view._ids[0] if self.list_view._ids else sample.WORKFLOWS[0]["id"]
            self.open_workflow(first, tab)
            return
        self.stack.setCurrentIndex(TABS.index(tab))
        self._sync_chrome(tab)
        if tab == "Workflows":
            self.list_view.refresh()
        elif tab == "Editor":
            QTimer.singleShot(0, self._place_overlays)

    def show_tab(self, tab: str):
        self.tabs.buttons[tab].setChecked(True)
        self._tab_changed(tab)

    def _sync_chrome(self, tab: str):
        on_list = tab == "Workflows"
        wf = self._workflow(self.current_id)
        self.title_label.setText("Workflows" if on_list or not wf else wf["name"])
        self.tag_button.setVisible(not on_list)
        self.wf_actions.setVisible(not on_list)

    def open_workflow(self, wid: str, tab: str = "Editor"):
        wf = self._workflow(wid)
        if not wf:
            return
        if self.run_button.is_loading:
            self._timer.stop()
            self.run_button.set_loading(False)
            self._finish_run_status()
        self._queue, self._current = [], None
        self.current_id = wid
        self._clear_canvas()
        self._draw(wf)
        self._show_agent(wf)
        self.active_toggle.blockSignals(True)
        self.active_toggle.setChecked(wf["status"] in ("running", "active"))
        self.active_toggle.blockSignals(False)
        self.active_label.setText("Draft" if wf["status"] == "draft" else "Active")
        self.show_tab(tab)
        self.log(f"Opened {wf['name']}  ·  runs as {sample.agent(wf['agent_id']).get('name', 'no agent')}")
        QTimer.singleShot(50, self.view.fit_graph)
        QTimer.singleShot(60, self._place_overlays)

    def new_workflow(self):
        dialog = NewWorkflowDialog(self.org_name, self)
        if dialog.exec() != NewWorkflowDialog.DialogCode.Accepted:
            if dialog.wants_agents_page:
                self.open_agents_requested.emit()
            return
        data = dialog.result_data()
        wid = f"wf-{len(sample.WORKFLOWS) + 1}-{abs(hash(data['name'])) % 10000}"
        sample.WORKFLOWS.append({"id": wid, "name": data["name"], "agent_id": data["agent_id"],
                                 "trigger": data["trigger"], "status": "draft",
                                 "last_run": "Never", "runs": 0, "new": True})
        self.list_view.refresh()
        self.open_workflow(wid)

    def _show_agent(self, wf: dict):
        index = self.agent_combo.findData(wf["agent_id"])
        self.agent_combo.setCurrentIndex(max(0, index))
        self.agent_employee.setText(agent_line(wf["agent_id"]))

    def _agent_changed(self, _index: int):
        wf = self._workflow(self.current_id)
        agent_id = self.agent_combo.currentData()
        if not wf or not agent_id or agent_id == wf["agent_id"]:
            return
        wf["agent_id"] = agent_id
        agent = sample.agent(agent_id)
        emp = sample.agent_employee(agent_id)
        self.agent_employee.setText(agent_line(agent_id))
        for node in self.scene.nodes():
            if node.key == "ai_agent":
                node.name = agent["name"]
                node.subtitle = f"AI · {emp.get('position', 'Agent')}"
                node.update()
                break
        self.log(f"Assigned to {agent['name']} ({emp.get('name', '?')})")
        self.list_view.refresh()

    def _active_toggled(self, on: bool):
        wf = self._workflow(self.current_id)
        if not wf:
            return
        if wf["status"] != "running" or not on:
            wf["status"] = "active" if on else "paused"
        self.active_label.setText("Active")
        self.log(f"{wf['name']} {'activated' if on else 'paused'}")
        self.list_view.refresh()

    def _save(self):
        wf = self._workflow(self.current_id)
        if wf:
            self.log(f"Saved {wf['name']}  ·  {len(self.scene.nodes())} steps")

    def set_organisation(self, name: str):
        self.org_name = name or "Organisation"
        self.org_label.setText(self.org_name)
        self.list_view.set_organisation(self.org_name)

    def _clear_canvas(self):
        self.scene.clearSelection()
        for node in self.scene.nodes():
            node.setSelected(True)
        self.scene.delete_selected()
        self.scene.reset_states()

    def _draw(self, wf: dict):
        s = self.scene
        agent = sample.agent(wf["agent_id"])
        emp = sample.agent_employee(wf["agent_id"])
        agent_name = agent.get("name", "AI agent")
        agent_sub = f"AI · {emp.get('position', 'Agent')}"
        if wf["id"] == "wf-invoice":
            trigger = s.add_node("webhook", QPointF(-640, 0), "Payment received", "Webhook trigger", trigger=True)
            ai = s.add_node("ai_agent", QPointF(-430, 0), agent_name, agent_sub)
            cond = s.add_node("if", QPointF(-220, 0), "Payment verified?", "If")
            money = s.add_node("tnm_mpamba", QPointF(0, -130), "Send mobile money", "TNM Mpamba")
            db = s.add_node("postgresql", QPointF(0, 130), "Record transaction", "PostgreSQL")
            api = s.add_node("http_api", QPointF(220, 0), "Update online system", "HTTP API")
            slack = s.add_node("slack", QPointF(430, 0), "Notify finance", "Send message")
            s.connect_nodes(trigger, ai)
            s.connect_nodes(ai, cond)
            s.connect_nodes(cond, money, 0)
            s.connect_nodes(cond, db, 1)
            s.connect_nodes(money, api)
            s.connect_nodes(db, api)
            s.connect_nodes(api, slack)
        else:
            key = wf["trigger"] if wf["trigger"] in CATALOG else "manual"
            trigger = s.add_node(key, QPointF(-430, 0), CATALOG[key].name, "Trigger", trigger=True)
            ai = s.add_node("ai_agent", QPointF(-220, 0), agent_name, agent_sub)
            s.connect_nodes(trigger, ai)
            if not wf.get("new"):
                cond = s.add_node("if", QPointF(-10, 0), "Needs approval?", "If")
                boss = sample.employee(emp.get("manager_id", ""))
                approve = s.add_node("approval" if "approval" in CATALOG else "slack", QPointF(200, -110),
                                     f"Ask {boss['position'] if boss else 'manager'}", "Approval")
                notify = s.add_node("slack", QPointF(200, 110), f"Notify {emp.get('department', 'team')}",
                                    "Send message")
                s.connect_nodes(ai, cond)
                s.connect_nodes(cond, approve, 0)
                s.connect_nodes(cond, notify, 1)
        self.log(f"Workflow loaded · {len(s.nodes())} nodes")

    def _tidy(self):
        self.view.fit_graph()

    # ------------------------------------------------------------ run (simulated)
    def _plan(self) -> list[NodeItem]:
        order, seen = [], set()
        frontier = sorted([n for n in self.scene.nodes() if n.in_port is None], key=lambda n: n.pos().x())
        while frontier:
            n = frontier.pop(0)
            if n in seen:
                continue
            seen.add(n)
            order.append(n)
            for e in n.edges:
                if e.src.node is n and (len(n.out_ports) == 1 or e.src.index == 0):
                    frontier.append(e.dst.node)
        return order

    def run(self):
        if self.run_button.is_loading:
            return
        self.scene.reset_states()
        self._queue = self._plan()
        if not self._queue:
            self.log("Nothing to run — add a trigger first")
            return
        self.run_button.set_loading(True)
        wf = self._workflow(self.current_id)
        if wf:
            self._status_before_run = wf["status"]
            wf["status"] = "running"
            self.list_view.refresh()
        self.log(f"Run started · {len(self._queue)} steps")
        if not self.log_view.isVisible():
            self._toggle_logs()
        self._current = None
        self._step()
        self._timer.start()

    def _step(self):
        if self._current:
            self._current.set_state("success")
            self.log(f"✓ {self._current.name}")
            for e in self._current.edges:
                if e.src.node is self._current:
                    e.active = True
                    e.update()
        if not self._queue:
            self._timer.stop()
            self._current = None
            self.log("Run finished")
            self.run_button.set_loading(False)
            self._finish_run_status()
            return
        self._current = self._queue.pop(0)
        self._current.set_state("running")

    def _finish_run_status(self):
        wf = self._workflow(self.current_id)
        if wf and self._status_before_run is not None:
            wf["status"] = "active" if self._status_before_run in ("running", "draft") else self._status_before_run
            wf["last_run"] = f"Today {datetime.now():%H:%M}"
            wf["runs"] += 1
            wf.pop("new", None)
            self.active_toggle.blockSignals(True)
            self.active_toggle.setChecked(wf["status"] in ("running", "active"))
            self.active_toggle.blockSignals(False)
            self.active_label.setText("Active")
            self.list_view.refresh()
        self._status_before_run = None

    def refresh_theme(self):
        self.subbar.setFixedHeight(theme.px(56, 50))
        self._fill_picker()
        self.scene.update()
