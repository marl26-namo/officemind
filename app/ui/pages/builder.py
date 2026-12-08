"""Workflow builder: canvas, floating tools, node picker, logs strip, simulated run."""
from datetime import datetime

from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from ..canvas import NODE, NodeItem, WorkflowScene, WorkflowView
from ..icons import node_pixmap
from ...data.integrations import CATALOG, CATEGORIES, DYNAMIC_CATEGORIES
from ..integration_hub import get_hub
from ..theme import theme
from ..widgets import (
    Chips, EmptyState, FadeStackedWidget, IconButton, IconLabel, Toggle, label, divider,
)


class BuilderPage(QWidget):
    def __init__(self):
        super().__init__()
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
        self.stack.addWidget(self._build_editor())
        self.stack.addWidget(EmptyState("list", "Executions for this workflow",
                                        "Runs from this workflow appear here. Open the Executions page for the full history."))
        self.stack.addWidget(EmptyState("star", "Evaluations",
                                        "Test your AI steps against example inputs and track quality over time."))
        root.addWidget(self.stack, 1)

        self._load_demo()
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
        row.addWidget(label("Personal", "muted"))
        row.addWidget(label("/", "caption"))
        row.addWidget(label("Invoice intake & approval", "h2"))
        row.addWidget(IconButton("tag", "Add tag", "ghost", 14))
        row.addStretch()
        self.tabs = Chips(["Editor", "Executions", "Evaluations"], "Editor", variant="tab")
        self.tabs.changed.connect(lambda t: self.stack.setCurrentIndex(["Editor", "Executions", "Evaluations"].index(t)))
        row.addWidget(self.tabs)
        row.addStretch()
        row.addWidget(label("Active", "muted"))
        row.addWidget(Toggle(True))
        row.addSpacing(6)
        row.addWidget(IconButton("refresh", "", "icon", 18, "Version history"))
        row.addWidget(IconButton("", "Save"))
        self.run_button = IconButton("play", "Run workflow", "primary", 14)
        self.run_button.clicked.connect(self.run)
        row.addWidget(self.run_button)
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
    def _load_demo(self):
        s = self.scene
        trigger = s.add_node("webhook", QPointF(-640, 0), "Payment received", "Webhook trigger", trigger=True)
        ai = s.add_node("ai_agent", QPointF(-430, 0), "Validate transaction", "AI · Tools agent")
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
        self.log("Workflow loaded · 7 nodes")
        QTimer.singleShot(50, self.view.fit_graph)
        QTimer.singleShot(60, self._place_overlays)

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
            return
        self._current = self._queue.pop(0)
        self._current.set_state("running")

    def refresh_theme(self):
        self.subbar.setFixedHeight(theme.px(56, 50))
        self._fill_picker()
        self.scene.update()
