"""Workflow builder: canvas, floating tools, node picker, logs strip, simulated run."""
from datetime import datetime

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QVBoxLayout, QWidget,
)

from ...agents import channels
from ...agents.routines import ai_routines, external_steps
from ..canvas import NODE, NodeItem, WorkflowScene, WorkflowView
from ..icons import node_pixmap
from ...data import sample
from ...data.integrations import CATALOG, CATEGORIES, DYNAMIC_CATEGORIES
from ...services import flows
from ...services.flow_library import FlowLibrary
from ...services.workspace import Workspace, WorkspaceError
from ..integration_hub import get_hub
from ..node_panel import NodePanel
from ..run_worker import RunWorker
from ...services.approvals import ApprovalStore
from ...services.connections import ConnectionStore
from ...services.runs import RunStore
from ...services.vault import CredentialVault
from ...services import node_config
from ..theme import theme
from ..widgets import (
    Chips, FadeStackedWidget, IconButton, IconLabel, Toggle, label, divider,
)
from .workflow_list import NewWorkflowDialog, WorkflowListView, agent_line, agent_snapshot

TABS = ["Workflows", "Editor"]


def _person_name(flow: dict) -> str:
    snapshot = flow["links"].get("agent") or {}
    return sample.agent(flow["links"].get("agent_id", "")).get("name") or snapshot.get("name", "")


class BuilderPage(QWidget):
    open_agents_requested = Signal()      # the AI Assistant asked for an agent
    ai_build_requested = Signal()         # open the AI Assistant tab to build a workflow

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.org_name = workspace.name if workspace else "Organisation"
        self.workspace = workspace
        self.library = FlowLibrary(workspace) if workspace else None
        self._open_stores(workspace)
        self._worker: RunWorker | None = None
        self.current_stem: str | None = None      # file name of the open workflow, no extension
        self.current_flow: dict | None = None
        self._dirty = False
        self._status_before_run: str | None = None
        self.scene = WorkflowScene()
        self.view = WorkflowView(self.scene)
        self._picker_anchor: tuple[NodeItem, int] | None = None
        self.scene.node_picker_requested.connect(self._open_picker_for_port)
        self._run_record: dict = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_subbar())

        self.stack = FadeStackedWidget()
        self.list_view = WorkflowListView(self.library)
        self.list_view.set_organisation(self.org_name)
        self.list_view.open_requested.connect(self.open_workflow)
        self.list_view.delete_requested.connect(self.delete_workflow)
        self.list_view.new_requested.connect(self.new_workflow)
        self.list_view.ai_requested.connect(self.build_with_ai)
        self.stack.addWidget(self.list_view)
        self.stack.addWidget(self._build_editor())
        root.addWidget(self.stack, 1)

        self.hub = get_hub()
        self.hub.changed.connect(self._integrations_changed)
        self.scene.selectionChanged.connect(lambda: None)
        self.scene.graph_changed.connect(self._mark_dirty)
        self.scene.moved.connect(self._mark_dirty)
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
        self.file_label = label("", "caption")
        row.addWidget(self.file_label)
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
        self.save_button = IconButton("", "Save")
        self.save_button.clicked.connect(self._save)
        actions.addWidget(self.save_button)
        self.live_check = QCheckBox("Send real requests")
        self.live_check.setToolTip("Off: test run, nothing is sent to the internet")
        actions.addWidget(self.live_check)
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
        self.node_panel = NodePanel()
        self.node_panel.connections = self.connections
        self.node_panel.workspace = self.workspace
        self.node_panel.hide()
        self.node_panel.changed.connect(lambda _n: self._mark_dirty())
        self.node_panel.test_requested.connect(self._test_node)
        self.scene.node_clicked.connect(self._open_node_panel)
        self.scene.graph_changed.connect(self.node_panel.node_removed)
        body.addWidget(self.node_panel)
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
        self.tool_bar = QFrame(self.view, objectName="FloatBar")
        tl = QVBoxLayout(self.tool_bar)
        tl.setContentsMargins(6, 6, 6, 6)
        tl.setSpacing(2)
        for name, tip, fn in [("plus", "Add node", self.toggle_picker),
                              ("search", "Search nodes", self.toggle_picker),
                              ("note", "Add sticky note", lambda: None),
                              ("sparkles", "Build with AI", self.build_with_ai)]:
            b = IconButton(name, "", "icon", 18, tip)
            b.setFixedSize(34, 34)
            b.clicked.connect(fn)
            tl.addWidget(b)
        return w

    def _place_overlays(self):
        self.zoom_bar.adjustSize()
        self.tool_bar.adjustSize()
        self.zoom_bar.move(16, self.view.height() - self.zoom_bar.height() - 16)
        self.tool_bar.move(self.view.width() - self.tool_bar.width() - 16, 16)
        self.zoom_bar.raise_()
        self.tool_bar.raise_()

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
            title = {"Triggers": "Triggers", "Actions": "Actions", "Logic": "Logic",
                     "Data transformation": "Data transformation", "AI": "AI",
                     "Integrations": "Integrations",
                     "Core": "Core nodes", "Plugins": "Your apps",
                     "Documents": "Files and documents", "Data": "Database",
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
            self.scene.park_nodes(stale)         # kept in the .flow file, hidden from the canvas
            self.scene.clearSelection()
            for node in stale:
                node.setSelected(True)
            self.scene.delete_selected()
            self.log(f"{len(stale)} step(s) hidden because their integration was removed; "
                     "adding it again brings them back")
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
        node.config = node_config.default_config(key, action)
        node.subtitle = node_config.summary(key, node.config) or node.subtitle
        self.scene.clearSelection()
        node.setSelected(True)
        self._open_node_panel(node)
        message = f"Added {node.name}"
        if connection_failed:
            message += " without a connection"
        self.log(message)

    def _open_picker_for_port(self, node: NodeItem, out_index: int):
        self.node_panel.close_panel()
        self._picker_anchor = (node, out_index)
        self.picker.show()
        self.search.setFocus()

    def _open_node_panel(self, node: NodeItem):
        self.picker.hide()
        self.node_panel.open_node(node)

    def toggle_picker(self):
        self._picker_anchor = None
        if not self.picker.isVisible():
            self.node_panel.close_panel()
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

    # ------------------------------------------------------------ workflows (.flow files)
    def _open_stores(self, workspace) -> None:
        """File-system stores that sit beside the .flow files (see services/datastore.py)."""
        self.vault = CredentialVault(workspace)
        self.runs = RunStore(workspace)
        self.approvals = ApprovalStore(workspace)
        self.connections = ConnectionStore(workspace)
        if hasattr(self, "node_panel"):
            self.node_panel.connections = self.connections
            self.node_panel.workspace = workspace

    def set_workspace(self, workspace: Workspace | None) -> None:
        """Point the page at another workspace folder (or none)."""
        self.flush()
        self.workspace = workspace
        self._open_stores(workspace)
        self.library = FlowLibrary(workspace) if workspace else None
        self.current_stem, self.current_flow, self._dirty = None, None, False
        self._clear_canvas()
        self.list_view.set_library(self.library)
        self.set_organisation(workspace.name if workspace else "")
        self.show_tab("Workflows")

    def _mark_dirty(self) -> None:
        if self.current_flow is not None:
            self._dirty = True

    def flush(self) -> None:
        """Write unsaved changes of the open workflow to its file."""
        if self.current_flow is not None and self._dirty:
            self._write(quiet=True)

    def _write(self, quiet: bool = False) -> bool:
        flow, stem = self.current_flow, self.current_stem
        if not flow or not stem or not self.library:
            return False
        nodes, edges = self.scene.to_graph()
        # Secrets (API keys, tokens, passwords) go to the credential vault, not the .flow file.
        flow["nodes"], flow["edges"] = flows.with_connections(self.vault.strip_nodes(flow["id"], nodes), edges), edges
        running = flow["status"] == "running" and self._status_before_run is not None
        if running:                              # a run in progress is never stored as the state
            flow["status"] = self._status_before_run
        try:
            self.library.save(stem, flow)
        except (WorkspaceError, OSError) as exc:
            self.log(f"Could not save {stem}.flow: {exc}")
            if not quiet:
                QMessageBox.warning(self, "Save workflow", f"{stem}.flow could not be saved.\n\n{exc}")
            return False
        finally:
            if running:
                flow["status"] = "running"
        self._dirty = False
        if not quiet:
            self.log(f"Saved {stem}.flow  ·  {len(nodes)} steps")
        return True

    def _tab_changed(self, tab: str):
        if tab != "Workflows" and self.current_stem is None:
            rows = self.list_view._ids
            if rows:
                self.open_workflow(rows[0], tab)
                return
            tab = "Workflows"
            self.tabs.buttons[tab].setChecked(True)
        if tab == "Workflows":
            self.flush()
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
        flow = self.current_flow
        self.title_label.setText("Workflows" if on_list or not flow else flow["name"])
        self.file_label.setText("" if on_list or not self.current_stem
                                else f"workflows/{self.current_stem}.flow")
        self.tag_button.setVisible(not on_list)
        self.wf_actions.setVisible(not on_list)

    def open_workflow(self, stem: str, tab: str = "Editor"):
        if not self.library:
            return
        self.flush()
        try:
            flow = self.library.load(stem)
        except (WorkspaceError, OSError) as exc:
            QMessageBox.warning(self, "Open workflow", f"{stem}.flow could not be opened.\n\n{exc}")
            return
        if self._worker is not None:             # a run is still going: stop it before switching
            self._worker.requestInterruption()
            self._worker.wait(3000)
            for sig in (self._worker.step, self._worker.done):
                sig.disconnect()
            self._worker = None
            self.run_button.set_loading(False)
            self._status_before_run = None
        self.node_panel.close_panel()
        self.current_stem, self.current_flow = stem, flow
        self._clear_canvas()
        flow["nodes"] = self.vault.hydrate_nodes(flow["id"], flow["nodes"])
        kept = self.scene.load_graph(flow["nodes"], flow["edges"])
        if not flow["nodes"]:
            self._starter_graph(flow)
        self._dirty = False
        self.active_toggle.blockSignals(True)
        self.active_toggle.setChecked(flow["status"] in ("running", "active"))
        self.active_toggle.blockSignals(False)
        self.active_label.setText("Draft" if flow["status"] == "draft" else "Active")
        self.show_tab(tab)
        agent = _person_name(flow)
        self.log(f"Opened {stem}.flow  ·  {len(self.scene.nodes())} steps  ·  runs as {agent or 'no agent'}")
        if kept:
            self.log(f"{kept} step(s) use an integration that is not available now; "
                     "they are kept in the file and come back when it is added again")
        QTimer.singleShot(50, self.view.fit_graph)
        QTimer.singleShot(60, self._place_overlays)

    def open_for_agent(self, agent_id: str):
        """Open this agent's workflow in the Editor tab, or make one from its routines."""
        if not self.library:
            return
        self.list_view.refresh()
        for wf in self.library.summaries():
            if wf["links"].get("agent_id") == agent_id and not wf.get("error"):
                self.open_workflow(wf["stem"], "Editor")
                return
        emp = sample.agent_employee(agent_id) or {}
        agent = sample.agent(agent_id) or {}
        name = f"{agent.get('name') or emp.get('name') or 'Agent'} routines"
        try:
            stem, _ = self.library.create(name, agent_id=agent_id, employee_id=emp.get("id", ""),
                                          agent=agent_snapshot(agent_id), trigger="manual")
        except (WorkspaceError, OSError) as exc:
            QMessageBox.warning(self, "Agent workflow",
                                f"The workflow could not be created.\n\n{exc}")
            self.show_tab("Workflows")
            return
        self.list_view.refresh()
        self.open_workflow(stem, "Editor")
        self._write(quiet=True)

    def new_workflow(self):
        if not self.library:
            return
        dialog = NewWorkflowDialog(self.org_name, self.library, self)
        if dialog.exec() != NewWorkflowDialog.DialogCode.Accepted:
            if dialog.wants_agents_page:
                self.open_agents_requested.emit()
            return
        data = dialog.result_data()
        emp = sample.agent_employee(data["agent_id"])
        try:
            stem, _ = self.library.create(
                data["name"], agent_id=data["agent_id"], employee_id=emp.get("id", ""),
                agent=agent_snapshot(data["agent_id"]), trigger=data["trigger"])
        except (WorkspaceError, OSError) as exc:
            QMessageBox.warning(self, "New workflow", f"The workflow could not be created.\n\n{exc}")
            return
        self.list_view.refresh()
        self.open_workflow(stem)
        self._write(quiet=True)          # store the starter steps right away

    def build_with_ai(self) -> None:
        """Open the AI Assistant tab, where the AI asks and drafts the workflow."""
        if self.library:
            self.ai_build_requested.emit()

    def open_ai_flow(self, flow: dict) -> None:
        """Check, save an AI-made workflow and show it on the canvas (no extra window)."""
        if not self.library or not self.workspace or not flow:
            return
        from ...services import workflow_file
        ok, report = workflow_file.verify(flow)
        if not report:
            report = "checked"
        if not ok:
            # The steps were already checked while they were made. A failed file check only
            # gets a note, so the person still gets the workflow in Workflows and on the
            # canvas, where it can be fixed.
            self.log(f"The AI workflow needs attention: {report}")
        stem = self.workspace.unique_flow_stem(flow["name"])
        try:
            self.library.save(stem, flow)
        except (WorkspaceError, OSError) as exc:
            QMessageBox.warning(self, "AI workflow",
                                f"The workflow could not be saved.\n\n{exc}")
            return
        self.list_view.refresh()
        self.open_workflow(stem, "Editor")
        self.log(f"AI built {stem}.flow  ·  {len(flow['nodes'])} steps  ·  file check {report}")
        # A step that still needs the person (an endpoint, an address) opens in its panel.
        QTimer.singleShot(150, self._focus_first_problem)

    def _focus_first_problem(self) -> None:
        """Select the first step whose settings the person must still fill in."""
        for node in self.scene.nodes():
            if node_config.problems(node.key, node.config):
                self.scene.clearSelection()
                node.setSelected(True)
                self._open_node_panel(node)
                self.log(f"{node.name} needs your details: "
                         f"{node_config.problems(node.key, node.config)[0]}")
                return

    def delete_workflow(self, stem: str) -> None:
        if not self.library:
            return
        answer = QMessageBox.question(
            self, "Delete workflow", f"Delete {stem}.flow? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if stem == self.current_stem:
            self.current_stem, self.current_flow, self._dirty = None, None, False
            self._clear_canvas()
        try:
            flow_id = self.library.load(stem)["id"]
            self.vault.forget_flow(flow_id)
            self.runs.forget_flow(flow_id)
        except (WorkspaceError, OSError, KeyError):
            pass
        self.library.delete(stem)
        self.list_view.refresh()

    def set_automation(self, service) -> None:
        """The listeners, so activating or pausing a workflow takes effect at once."""
        self._automation = service

    def _active_toggled(self, on: bool):
        flow = self.current_flow
        if not flow:
            return
        if flow["status"] != "running" or not on:
            flow["status"] = "active" if on else "paused"
        self.active_label.setText("Active")
        self.log(f"{flow['name']} {'activated' if on else 'paused'}")
        self._write(quiet=True)
        self.list_view.refresh()
        service = getattr(self, "_automation", None)
        if service is not None:
            try:
                service.refresh()
            except Exception:                 # a busy service must not block the editor
                pass

    def _save(self):
        if self.current_flow:
            self._write()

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
        self.scene._orphan_nodes, self.scene._orphan_edges = [], []

    def _starter_graph(self, flow: dict):
        """Trigger, then the agent, then the routine steps that need a tool.

        The AI box keeps its plain size and shows no routine text. Messaging, payment
        and integration steps become nodes after it, so the chain continues to the tools.
        """
        s = self.scene
        links = flow["links"]
        snapshot = links.get("agent") or {}
        agent_name = snapshot.get("name") or "AI agent"
        agent_sub = f"AI · {snapshot.get('position') or 'Agent'}"
        key = flow.get("trigger") if flow.get("trigger") in CATALOG else "manual"
        trigger = s.add_node(key, QPointF(-430, 0), CATALOG[key].name, "Trigger", trigger=True)
        ai = s.add_node("ai_agent", QPointF(-220, 0), agent_name, agent_sub)
        emp = sample.agent_employee(links.get("agent_id", "")) or {}
        routines = emp.get("routines") or []
        cfg = node_config.ensure_config("ai_agent", {"agent_id": links.get("agent_id", "")})
        ai.config = cfg
        cfg["routines"] = ai_routines(routines)
        s.connect_nodes(trigger, ai)
        previous, x = ai, -220
        learned = []
        for step in external_steps(routines):
            key = self._routine_node_key(step["kind"])
            if not key:
                # No integrated system or node for it: the AI agent does it as a routine.
                learned.append(step["text"])
                continue
            x += 190
            node = s.add_node(key, QPointF(x, 0), step["text"][:44],
                              f"{step['kind']} · {step['routine']}"[:60])
            node.config = node_config.default_config(node.key)
            s.connect_nodes(previous, node)
            previous = node
        if learned:
            cfg["routines"] = [*cfg["routines"], {
                "id": "rt_work", "name": "Other work",
                "steps": [{"text": text, "kind": "Knowledge"} for text in learned]}]
            cfg["instruction"] = "\n".join(f"- {text}" for text in learned)
            cfg["use_tools"] = True
        ai.sync_size()

    @staticmethod
    def _routine_node_key(kind: str) -> str:
        """The integration node a routine step needs, or '' when no node can do it."""
        wanted = {"Messaging": ("Messaging channel",),
                  "Payment": ("Mobile money", "Online banking"),
                  "Integration": ("REST API", "OAuth app", "MCP server", "Database", "Custom")}
        for type_name in wanted.get(kind, ()):
            for item in CATALOG.values():
                if item.dynamic and item.kind == type_name:
                    return item.key
        return ""

    def _tidy(self):
        self.view.fit_graph()

    # ------------------------------------------------------------ run (simulated)
    def run(self):
        """Run the open workflow with the executor (test run unless 'Send real requests' is on)."""
        if self.run_button.is_loading or self.current_flow is None:
            return
        if not self.scene.nodes():
            self.log("Nothing to run — add a trigger first")
            return
        self._write(quiet=True)
        self.scene.reset_states()
        nodes, edges = self.scene.to_graph()
        flow = {"id": self.current_flow["id"], "name": self.current_flow.get("name", ""),
                "nodes": flows.with_connections(nodes, edges), "edges": edges}
        live = self.live_check.isChecked()
        self._run_record = self.runs.start(flow, "live" if live else "test")
        wf = self.current_flow
        self._status_before_run = wf["status"]
        wf["status"] = "running"
        self.run_button.set_loading(True)
        self.log(f"{'Live' if live else 'Test'} run started")
        if not self.log_view.isVisible():
            self._toggle_logs()
        from ...automation.platform import Environment
        initial = {}
        if self.workspace is not None:
            values = Environment(self.workspace).run_values()
            if values:
                initial["env"] = values
        self._worker = RunWorker(flow, dry_run=not live, approvals=self.approvals,
                                 run_id=self._run_record["id"], connections=self.connections,
                                 custom_lookup=lambda k: (self.hub.store.get(k) or {}).get("config"),
                                 mail=channels.load_from_workspace(self.workspace),
                                 workspace=self.workspace, agent_runner=self._agent_runner,
                                 initial=initial, parent=self)
        self._worker.step.connect(self._on_run_step)
        self._worker.done.connect(self._on_run_done)
        self._worker.start()

    def _agent_runner(self, text: str, provider_id: str, context: dict) -> dict:
        """Let an AI Agent step do real work with the tools turned on in Connect → Tools."""
        from ...services import ai, ai_tools, tool_chat
        provider = provider_id or ai.default_provider_id()
        if not provider:
            raise ValueError("No AI provider is set up. Add one under Integrations → Add → AI provider.")
        role = str((context or {}).get("owner_position") or "")
        chat = tool_chat.ToolChat(provider, ai_tools.Toolbox(self.workspace, role=role),
                                  autonomous=True)
        return chat.send(text)

    def _test_node(self, node) -> None:
        """Run one node with sample data, so a person can check its settings."""
        if node is None or self.current_flow is None:
            return
        self._write(quiet=True)
        nodes, edges = self.scene.to_graph()
        flow = {"id": self.current_flow["id"], "name": self.current_flow.get("name", ""),
                "nodes": flows.with_connections(nodes, edges), "edges": edges}
        from ...automation import test_node
        try:
            step = test_node(
                flow, node.node_id, {}, connections=self.connections,
                custom_lookup=lambda k: (self.hub.store.get(k) or {}).get("config"),
                mail=channels.load_from_workspace(self.workspace),
                workspace=self.workspace, agent_runner=self._agent_runner, dry_run=True)
        except Exception as exc:                       # noqa: BLE001 - shown in the log
            node.set_state("error")
            self.log(f"Test {node.name} failed: {exc}")
            return
        node.set_state({"success": "success", "skipped": "success", "error": "error",
                        "waiting": "running"}.get(step.get("status"), "idle"))
        note = f" · {step['note']}" if step.get("note") else ""
        self.log(f"Test {node.name}: {step.get('status')}{note}")
        if step.get("output") not in (None, {}, ""):
            self.log(f"Output: {str(step['output'])[:300]}")

    def _on_run_step(self, step: dict):
        node = next((n for n in self.scene.nodes() if n.node_id == step["node_id"]), None)
        state = {"success": "success", "skipped": "success", "error": "error", "waiting": "running"}[step["status"]]
        if node is not None:
            node.set_state(state)
            if state == "success":
                for e in node.edges:
                    if e.src.node is node:
                        e.active = True
                        e.update()
        mark = {"success": "✓", "skipped": "–", "error": "✗", "waiting": "…"}[step["status"]]
        note = f" · {step['note']}" if step.get("note") else ""
        self.log(f"{mark} {step['name']}{note}")

    def _on_run_done(self, result: dict):
        record = dict(self._run_record)
        record.update(status=result["status"], steps=result["steps"], finished=result.get("finished", ""))
        self.runs.save(record)
        if result.get("error"):
            self.log(f"Run failed: {result['error']}")
        self.log(f"Run {result['status']}  ·  saved in runs/{record['id']}.json")
        self.run_button.set_loading(False)
        self._finish_run_status()
        self._worker = None

    def _finish_run_status(self):
        wf = self.current_flow
        if wf and self._status_before_run is not None:
            wf["status"] = "active" if self._status_before_run in ("running", "draft") else self._status_before_run
            wf["stats"]["last_run"] = f"Today {datetime.now():%H:%M}"
            wf["stats"]["runs"] = int(wf["stats"].get("runs", 0)) + 1
            self.active_toggle.blockSignals(True)
            self.active_toggle.setChecked(wf["status"] in ("running", "active"))
            self.active_toggle.blockSignals(False)
            self.active_label.setText("Active")
            self._write(quiet=True)
            self.list_view.refresh()
        self._status_before_run = None

    def refresh_theme(self):
        self.subbar.setFixedHeight(theme.px(56, 50))
        self._fill_picker()
        self.scene.update()
