"""Integration Manager: governed connectors, their health, limits and permissions.

This is the operations face of the Integrations page. Apps and custom integrations
are added on the other view; here the same systems are approved for use by the AI
and the action engine, tested, and limited to what they may do. Credentials are
never shown: a connector only stores routing settings and points at a saved
connection.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QSpinBox, QVBoxLayout, QWidget,
)

from ...ops import ConnectorError, Limits, spec_for_kind
from ...services.ops_service import LIVE_NOTE, SIMULATION_NOTE
from ..ops_hub import OpsHub
from ..widgets import Badge, Card, IconButton, IconLabel, label, scrolled

CONFIG_FIELDS = {
    "HTTP API": (("url", "Address (https://…)"),),
    "MCP server": (("url", "Server URL (https://…)"), ("tunnel", "Tunnel name (optional)")),
    "Database": (("connection", "Connection name or DSN"),),
    "Files and workbooks": (("root", "Permitted folder"),),
    "Messaging": (("service", "Service name"), ("url", "Send address (optional)")),
    "Payments": (("provider", "Provider name"), ("url", "API address (optional)")),
    "AI provider": (("url", "Base URL (https://…)"), ("model", "Model name")),
    "Desktop automation": (("application", "Application name"),),
    "Browser automation": (("profile", "Browser profile name"),),
}


class ConnectorDialog(QDialog):
    """Add or edit one connector. Nothing is saved until Save is pressed."""

    def __init__(self, hub: OpsHub, parent=None, existing: dict | None = None):
        super().__init__(parent)
        self.hub, self.existing = hub, existing
        self.setWindowTitle("Edit connector" if existing else "Add connector")
        self.setMinimumSize(560, 620)
        self.setModal(True)
        self.saved: dict | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.setSpacing(12)
        root.addWidget(label(self.windowTitle(), "h1"))
        root.addWidget(label(
            "A connector declares what OfficeMind may do in an existing system. It holds "
            "no business records and no credentials.", "muted", True))

        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Sage finance")
        form.addRow("Name", self.name)
        self.kind = QComboBox()
        for kind in hub.stack.connector_kinds():
            self.kind.addItem(kind, kind)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        form.addRow("Kind", self.kind)
        self.description = QLineEdit()
        self.description.setPlaceholderText("Optional: what does this reach?")
        form.addRow("Description", self.description)
        root.addLayout(form)

        routing = QWidget()
        self.routing_form = QFormLayout(routing)
        self.routing_form.setContentsMargins(0, 0, 0, 0)
        self.routing_form.setVerticalSpacing(9)
        self.config_inputs: dict[str, QLineEdit] = {}
        for key, _ in CONFIG_FIELDS["HTTP API"]:
            pass
        self._all_keys = sorted({key for fields in CONFIG_FIELDS.values() for key, _ in fields})
        for key in self._all_keys:
            edit = QLineEdit()
            self.config_inputs[key] = edit
        root.addWidget(label("ROUTING", "section"))
        root.addWidget(routing)

        root.addWidget(label("PERMISSIONS", "section"))
        self.permission_box = QWidget()
        self.permission_col = QVBoxLayout(self.permission_box)
        self.permission_col.setContentsMargins(0, 0, 0, 0)
        self.permission_col.setSpacing(4)
        self.permission_checks: dict[str, QCheckBox] = {}
        root.addWidget(self.permission_box)

        root.addWidget(label("WRITE LIMITS", "section"))
        limits_row = QHBoxLayout()
        self.per_hour = QSpinBox()
        self.per_hour.setRange(0, 10000)
        self.per_day = QSpinBox()
        self.per_day.setRange(0, 100000)
        self.payload = QSpinBox()
        self.payload.setRange(1000, 5_000_000)
        self.payload.setSingleStep(1000)
        for title, spin in (("Per hour", self.per_hour), ("Per day", self.per_day),
                            ("Payload bytes", self.payload)):
            col = QVBoxLayout()
            col.addWidget(label(title, "caption"))
            col.addWidget(spin)
            limits_row.addLayout(col)
        limits_row.addStretch()
        root.addLayout(limits_row)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        root.addWidget(self.error)
        root.addStretch()

        buttons = QHBoxLayout()
        self.test_button = IconButton("bolt", "Test", "outline", 13,
                                      "Check that this connector can be reached")
        self.test_button.clicked.connect(self._test)
        buttons.addWidget(self.test_button)
        buttons.addStretch()
        cancel = IconButton("", "Cancel", "outline", 13)
        cancel.clicked.connect(self.reject)
        save = IconButton("check", "Save changes" if existing else "Add connector", "primary", 13)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        if existing:
            self.name.setText(existing.get("name", ""))
            self.description.setText(existing.get("description", ""))
            index = self.kind.findData(existing.get("kind", ""))
            self.kind.setCurrentIndex(max(0, index))
            for key, edit in self.config_inputs.items():
                edit.setText(str((existing.get("config") or {}).get(key, "")))
            granted = set(existing.get("granted") or [])
            limits = existing.get("limits") or {}
            self.per_hour.setValue(int(limits.get("max_writes_per_hour", 30)))
            self.per_day.setValue(int(limits.get("max_writes_per_day", 200)))
            self.payload.setValue(int(limits.get("max_payload_bytes", 64_000)))
        else:
            self.test_button.setEnabled(False)
            self.per_hour.setValue(30)
            self.per_day.setValue(200)
            self.payload.setValue(64_000)
        self._kind_changed()
        if existing:
            for scope, box in self.permission_checks.items():
                box.setChecked(scope in set(existing.get("granted") or []))

    # -- kind-dependent controls
    def current_kind(self) -> str:
        return self.kind.currentData()

    def _kind_changed(self) -> None:
        while self.routing_form.rowCount():
            self.routing_form.takeRow(0)      # keep the input widgets for reuse
        self.wanted_keys = set()
        for key, title in CONFIG_FIELDS.get(self.current_kind(), ()):
            self.wanted_keys.add(key)
            self.routing_form.addRow(title, self.config_inputs[key])
        while self.permission_col.count():
            item = self.permission_col.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        self.permission_checks = {}
        spec = spec_for_kind(self.current_kind())
        for permission in spec.permissions:
            box = QCheckBox(f"{permission.description}  ({permission.scope})")
            self.permission_checks[permission.scope] = box
            self.permission_col.addWidget(box)
        self.permission_col.addWidget(label(
            "A write always needs the integrated system's own authorization.", "caption", True))

    # -- test and save
    def _candidate(self) -> dict:
        return {
            "name": self.name.text().strip(), "kind": self.current_kind(),
            "description": self.description.text().strip(),
            "config": {key: self.config_inputs[key].text().strip()
                       for key in getattr(self, "wanted_keys", set())},
            "granted": [scope for scope, box in self.permission_checks.items() if box.isChecked()],
            "limits": Limits(self.per_hour.value(), self.per_day.value(), self.payload.value()),
        }

    def _test(self) -> None:
        if not self.existing:
            return
        result = self.hub.stack.test_connector(self.existing["id"])
        detail = result.get("detail") or ("Connected." if result.get("ok") else "Not connected.")
        badge = "passed" if result.get("ok") else "failed"
        self._show_error(f"Connection test {badge}: {detail}", error=not result.get("ok"))

    def _show_error(self, message: str, error: bool = True) -> None:
        self.error.setText(message)
        self.error.setProperty("role", "caption")
        self.error.show()

    def _save(self) -> None:
        data = self._candidate()
        try:
            if self.existing:
                self.saved = self.hub.service.update_connector(self.existing["id"], **data)
            else:
                self.saved = self.hub.service.add_connector(**data)
        except ConnectorError as exc:
            self._show_error(str(exc))
            return
        self.hub.notify()
        self.accept()


class GatewayDialog(QDialog):
    """Where OfficeMindSign lives, and whether this build uses simulation."""

    def __init__(self, hub: OpsHub, parent=None):
        super().__init__(parent)
        self.hub = hub
        self.setWindowTitle("OfficeMindSign gateway")
        self.setMinimumWidth(520)
        self.setModal(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.setSpacing(12)
        root.addWidget(label("Where the native system's sign-in happens", "h2"))
        root.addWidget(label(
            "OfficeMindSign is a gateway, not an approval system. It opens the integrated "
            "system's own sign-in or approval step and returns that system's reference. "
            "OfficeMind keeps no employee accounts, roles or approval decisions.",
            "muted", True))
        form = QFormLayout()
        self.simulate = QCheckBox("Use simulation mode (no live system is contacted)")
        self.simulate.setChecked(hub.stack.simulated)
        self.url = QLineEdit(hub.stack.gateway_url)
        self.url.setPlaceholderText("https://sign.example.com")
        form.addRow(self.simulate)
        form.addRow("Gateway address", self.url)
        root.addLayout(form)
        self.note = label(SIMULATION_NOTE if hub.stack.simulated else LIVE_NOTE, "caption", True)
        root.addWidget(self.note)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        root.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = IconButton("", "Cancel", "outline", 13)
        cancel.clicked.connect(self.reject)
        save = IconButton("check", "Save", "primary", 13)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

    def _save(self) -> None:
        simulated = self.simulate.isChecked()
        url = self.url.text().strip()
        if not simulated and not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            self.error.setText("Enter the OfficeMindSign gateway's https:// address.")
            self.error.show()
            return
        try:
            self.hub.service.set_mode(simulated=simulated, gateway_url=url)
        except Exception as exc:                        # noqa: BLE001 - shown to the person
            self.error.setText(str(exc))
            self.error.show()
            return
        self.hub.notify()
        self.accept()


class ConnectorCard(Card):
    def __init__(self, manager: "ConnectorManager", record: dict):
        super().__init__(16, 8)
        self.manager, self.record = manager, record
        connector_id = record["id"]
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(IconLabel("plug", 20, "accent"))
        names = QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(label(record.get("name", "Connector"), "h2"))
        names.addWidget(label(f"{record.get('kind', '')} · "
                              f"{record.get('connection_id') and 'saved connection' or 'routing only'}",
                              "caption"))
        top.addLayout(names, 1)
        status = record.get("status", "not tested")
        tone = {"connected": "ok", "failed": "err"}.get(status, "neutral")
        top.addWidget(Badge(status.title(), tone), 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)
        self.body.addWidget(label(record.get("description", ""), "muted", True))

        caps = manager.hub.stack.capabilities(connector_id)
        if caps:
            cap_row = QHBoxLayout()
            cap_row.setSpacing(6)
            for cap in caps:
                cap_row.addWidget(Badge(
                    f"{cap['name']}{'' if cap['granted'] else ' · no permission'}",
                    "info" if cap["granted"] else "neutral"))
            cap_row.addStretch()
            self.body.addLayout(cap_row)
        limits = record.get("limits") or {}
        self.body.addWidget(label(
            f"Limits: {limits.get('max_writes_per_hour', 0)} writes/hour · "
            f"{limits.get('max_writes_per_day', 0)} per day · "
            f"{int(limits.get('max_payload_bytes', 0)):,} bytes", "caption"))

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        test = IconButton("bolt", "Test", "outline", 12)
        test.clicked.connect(lambda: manager.test(connector_id))
        edit = IconButton("settings", "Manage", "", 12)
        edit.clicked.connect(lambda: manager.edit(connector_id))
        remove = IconButton("trash", "Remove", "danger", 12)
        remove.clicked.connect(lambda: manager.remove(connector_id))
        buttons.addWidget(test)
        buttons.addWidget(edit)
        buttons.addWidget(remove)
        buttons.addStretch()
        self.body.addLayout(buttons)


class ConnectorManager(QWidget):
    """The list of governed connectors and the actions that keep them healthy."""

    def __init__(self, hub: OpsHub):
        super().__init__()
        self.hub = hub
        self._cards: list[ConnectorCard] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        self.banner = Card(14, 8)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.banner_icon = IconLabel("alert", 18, "warn")
        row.addWidget(self.banner_icon)
        banner_text = QVBoxLayout()
        banner_text.setSpacing(1)
        self.banner_title = label("Simulation mode", "h3")
        self.banner_note = label(SIMULATION_NOTE, "caption", True)
        banner_text.addWidget(self.banner_title)
        banner_text.addWidget(self.banner_note)
        row.addLayout(banner_text, 1)
        self.gateway_button = IconButton("shield", "Gateway", "outline", 13)
        self.gateway_button.clicked.connect(self.open_gateway)
        row.addWidget(self.gateway_button)
        self.banner.body.addLayout(row)
        outer.addWidget(self.banner)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        add = IconButton("plus", "Add connector", "primary", 13)
        add.clicked.connect(self.add_connector)
        self.import_button = IconButton("download", "Import integrations", "", 13,
                                        "Register existing integrations as connectors")
        self.import_button.clicked.connect(self.import_integrations)
        refresh = IconButton("refresh", "Refresh", "", 13)
        refresh.clicked.connect(self.reload)
        actions.addWidget(add)
        actions.addWidget(self.import_button)
        actions.addWidget(refresh)
        actions.addStretch()
        self.count_label = label("", "caption")
        actions.addWidget(self.count_label)
        outer.addLayout(actions)

        self.list_host = QWidget()
        self.list_col = QVBoxLayout(self.list_host)
        self.list_col.setContentsMargins(0, 0, 0, 0)
        self.list_col.setSpacing(12)
        outer.addWidget(scrolled(self.list_host), 1)

        self.hub.changed.connect(self.reload)
        self.reload()

    # -- state
    def reload(self) -> None:
        stack = self.hub.stack
        self.banner_title.setText("Simulation mode" if stack.simulated else "Live mode")
        self.banner_note.setText(SIMULATION_NOTE if stack.simulated else LIVE_NOTE)
        self.banner_icon.set_icon("alert" if stack.simulated else "shield",
                                  "warn" if stack.simulated else "ok")
        while self.list_col.count():
            item = self.list_col.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cards = []
        records = stack.registry.list()
        self.count_label.setText(f"{len(records)} connector{'s' if len(records) != 1 else ''}")
        if not records:
            self.list_col.addWidget(label(
                "No connectors yet. Add a connector, or import the integrations you "
                "already set up on the Apps view.", "muted", True))
        for record in records:
            card = ConnectorCard(self, record)
            self._cards.append(card)
            self.list_col.addWidget(card)
        self.list_col.addStretch()

    # -- actions
    def add_connector(self) -> None:
        ConnectorDialog(self.hub, self).exec()

    def edit(self, connector_id: str) -> None:
        record = self.hub.stack.registry.get(connector_id)
        if record is None:
            return
        ConnectorDialog(self.hub, self, existing=record).exec()

    def remove(self, connector_id: str) -> None:
        record = self.hub.stack.registry.get(connector_id) or {}
        answer = QMessageBox.question(
            self, "Remove connector",
            f"Remove {record.get('name', 'this connector')}? Operations that use it "
            "can no longer run.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.hub.service.remove_connector(connector_id)
            self.hub.notify()

    def test(self, connector_id: str) -> None:
        result = self.hub.stack.test_connector(connector_id)
        detail = result.get("detail") or ""
        QMessageBox.information(
            self, "Connection test",
            ("Passed. " if result.get("ok") else "Failed. ") + detail)
        self.reload()

    def import_integrations(self) -> None:
        result = self.hub.sync(announce=False)
        self.hub.notify()
        lines = [f"Added {len(result['added'])} connector(s)."]
        if result["skipped"]:
            lines += [f"Skipped {item['name']}: {item['reason']}" for item in result["skipped"]]
        QMessageBox.information(self, "Import integrations", "\n".join(lines))

    def open_gateway(self) -> None:
        GatewayDialog(self.hub, self).exec()
