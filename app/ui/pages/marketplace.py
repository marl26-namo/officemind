"""Integrations marketplace with editable API, payment and database connections."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from ..icons import NODE_ICON_FILES, node_pixmap, tile_pixmap
from ...data.integrations import CATALOG, CATEGORIES, ONLINE_PLUGINS
from ...services.integrations import INTEGRATION_TYPES, custom_as_integration, plugin_as_integration
from ..integration_hub import get_hub
from ..ops_hub import get_ops_hub
from ..responsive import PageMargins
from .connector_manager import ConnectorManager
from .integration_dialog import AddIntegrationDialog, add_integration_flow, edit_integration_flow
from ..widgets import Badge, Card, Chips, IconButton, PageHeader, label, scrolled


CATEGORY_ICONS = {
    "All": "grid", "APIs": "link", "Databases": "database", "Mobile Money": "card",
    "Online Banking": "shield", "AI": "bot", "Messaging": "mail", "Custom": "gear",
    "Other": "dots",
}


class IntegrationCard(Card):
    def __init__(self, it, custom=False, on_manage=None, installed=None, on_toggle=None):
        super().__init__(16, 10)
        self.it, self.custom = it, custom
        self.on_manage, self.on_toggle = on_manage, on_toggle
        # Online apps are added / removed; built-in cards keep their local Connect toggle.
        self.connected = bool(installed) if on_toggle else bool(getattr(it, "connected", False))
        self.setMinimumHeight(176)
        top = QHBoxLayout(); top.setSpacing(12)
        pix = (node_pixmap(it.key, 44)
               if it.key in CATALOG or it.key in NODE_ICON_FILES
               else tile_pixmap(it.mono, it.color, 44))
        ic = QLabel(); ic.setPixmap(pix); ic.setFixedSize(44, 44); top.addWidget(ic)
        c = QVBoxLayout(); c.setSpacing(1); c.addWidget(label(it.name, "h2")); c.addWidget(label(it.kind or it.category, "caption")); top.addLayout(c, 1)
        self.badge = Badge("Added" if on_toggle else "Configured", "ok"); top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top); self.body.addWidget(label(it.desc, "muted", True))
        if it.url:
            self.body.addWidget(label(it.url, "caption", True))
        self.body.addStretch()
        self.btn = IconButton("settings" if custom else "plus", "Manage" if custom else "Connect", "outline", 13)
        self.btn.clicked.connect(self._manage); self.body.addWidget(self.btn); self._sync()
    def _manage(self):
        if self.custom and self.on_manage: self.on_manage(self.it)
        elif self.on_toggle: self.on_toggle(self.it, not self.connected)
        else: self.connected = not self.connected; self._sync()
    def _sync(self):
        self.badge.setVisible(self.connected)
        if self.on_toggle:
            self.btn.setText("Remove" if self.connected else "Add")
        else:
            self.btn.setText("Manage" if self.connected or self.custom else "Connect")


class MarketplacePage(QWidget):
    def __init__(self):
        super().__init__(); self.hub = get_hub()
        inner = QWidget(); col = QVBoxLayout(inner); col.setContentsMargins(32, 28, 32, 32); PageMargins(self, col); col.setSpacing(18)
        head = PageHeader("Integrations", "Connect online apps, MCP servers, mobile money, banks, databases and APIs. Everything you add is a step you can use in workflows.")
        self.add_button = IconButton("plus", "Add", "primary", 14); self.add_menu = QMenu(self)
        self.add_menu.addAction("Add MCP server", lambda: add_integration_flow(self, self.hub, "MCP server"))
        self.add_menu.addAction("Add custom integration", self._add_integration)
        self.add_button.clicked.connect(lambda: self.add_menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft())))
        head.add_action(self.add_button); col.addWidget(head)
        bar = QHBoxLayout(); self.filter_bar = bar; bar.setSpacing(12)
        self.search = QLineEdit(placeholderText="Search integrations…"); self.search.setMinimumWidth(180); self.search.setMaximumWidth(300); self.search.textChanged.connect(self._apply); bar.addWidget(self.search)
        groups = [c for c in dict.fromkeys(t.category for t in INTEGRATION_TYPES.values())
                  if c != "Online apps"]
        chips = [(name, CATEGORY_ICONS.get(name, "tag")) for name in ["All", *groups, "Other"]]
        self.chips = Chips(chips, "All")
        self.chips.changed.connect(lambda _: self._apply())
        self.chip_scroll = QScrollArea(); self.chip_scroll.setWidgetResizable(False); self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame); self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded); self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); self.chips.setFixedSize(self.chips.sizeHint()); self.chip_scroll.setWidget(self.chips); self.chip_scroll.setFixedHeight(self.chips.sizeHint().height()+4); bar.addWidget(self.chip_scroll, 1); bar.addStretch(); col.addLayout(bar)
        self.grid = QGridLayout(); self.grid.setSpacing(16); col.addLayout(self.grid); col.addStretch()
        self.cards = [IntegrationCard(i) for i in CATALOG.values() if not i.core and not i.dynamic]
        self.custom_cards = self._dynamic_cards()
        self._visible = self.cards + self.custom_cards; self._cols = 3; self._layout()
        # One page, two views: the apps themselves, and the governed connectors that
        # the operations layer may use.
        self.ops_hub = get_ops_hub()
        self.apps_view = scrolled(inner)
        self.connector_manager = ConnectorManager(self.ops_hub)
        self.connector_view = QWidget()
        connector_layout = QVBoxLayout(self.connector_view)
        connector_layout.setContentsMargins(32, 20, 32, 24)
        PageMargins(self, connector_layout)
        connector_layout.addWidget(self.connector_manager, 1)
        self.mode_switch = Chips(["Apps", "Connectors"], "Apps")
        self.mode_switch.changed.connect(self._switch_view)
        switch_row = QWidget()
        switch_layout = QHBoxLayout(switch_row)
        switch_layout.setContentsMargins(32, 16, 32, 0)
        switch_layout.addWidget(self.mode_switch)
        switch_layout.addStretch()
        self.view_stack = QStackedWidget()
        for view in (self.apps_view, self.connector_view):
            self.view_stack.addWidget(view)
        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)
        root.addWidget(switch_row)
        root.addWidget(self.view_stack, 1)
        self.hub.changed.connect(self._rebuild_custom)
    def _custom_card(self, record):
        it = custom_as_integration(record)
        it = replace(it, category=INTEGRATION_TYPES[record["type"]].category)
        return IntegrationCard(it, True, self._manage_custom)
    def _online_card(self, plugin):
        return IntegrationCard(plugin_as_integration(plugin), installed=self.hub.is_installed(plugin.key), on_toggle=self._toggle_online)
    def _dynamic_cards(self):
        return [self._online_card(p) for p in ONLINE_PLUGINS] + [self._custom_card(r) for r in self.hub.custom_items()]
    def _toggle_online(self, it, install):
        if not install:
            answer = QMessageBox.question(self, "Remove integration", f"Remove {it.name}? Workflow steps that use it are removed too.",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes: return
        self.hub.set_installed(it.key, install)
    def _rebuild_custom(self):
        for card in self.custom_cards:
            card.setParent(None); card.deleteLater()
        self.custom_cards = self._dynamic_cards()
        # A new or changed integration becomes a governed connector right away;
        # it starts read-only until a write permission is granted here.
        self.ops_hub.sync(announce=False)
        self.connector_manager.reload()
        self._apply()
    def _switch_view(self, name: str):
        self.view_stack.setCurrentWidget(self.apps_view if name == "Apps" else self.connector_view)
        if name == "Connectors":
            self.ops_hub.sync(announce=False)
            self.connector_manager.reload()

    def _add_integration(self): add_integration_flow(self, self.hub)
    def _manage_custom(self, item): edit_integration_flow(self, self.hub, item.key)
    def _apply(self):
        q, cat = self.search.text().strip().lower(), self.chips.current()
        all_cards = self.cards + self.custom_cards
        self._visible = [c for c in all_cards if (cat == "All" or c.it.category == cat) and (q in c.it.name.lower() or q in c.it.desc.lower())]
        self._layout()
    def _layout(self):
        while self.grid.count(): self.grid.takeAt(0)
        for c in self.cards + self.custom_cards: c.setVisible(c in self._visible)
        for i,c in enumerate(self._visible): self.grid.addWidget(c, i//self._cols, i%self._cols)
        for k in range(self._cols): self.grid.setColumnStretch(k,1)
    def resizeEvent(self,e): super().resizeEvent(e); self._update_responsive_layout()
    def showEvent(self,e): super().showEvent(e); self._update_responsive_layout()
    def _update_responsive_layout(self):
        compact=self.width()<960; self.filter_bar.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self.search.setFixedWidth(max(180,min(300,self.width()-80 if compact else self.width()-700)))
        cols=max(1,min(4,(self.width()-64)//300))
        if cols != self._cols: self._cols=cols; self._layout()
