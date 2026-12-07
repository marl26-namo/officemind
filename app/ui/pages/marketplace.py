"""Integrations marketplace with editable API, payment and database connections."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)

from ..icons import node_pixmap
from ...data.integrations import CATALOG, CATEGORIES, Integration
from ..responsive import PageMargins
from ..widgets import Badge, Card, Chips, IconButton, PageHeader, label, scrolled


def _connections_path() -> Path:
    root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    root.mkdir(parents=True, exist_ok=True)
    return root / "custom_integrations.json"


class AddIntegrationDialog(QDialog):
    """Compact guided integration setup: type, identity, then connection details."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add integration")
        self.setMinimumSize(560, 620)
        self.setModal(True)
        self.result_data = None
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.setSpacing(14)
        root.addWidget(label("Connect an online system", "h1"))
        root.addWidget(label("Set up a database connection or an HTTP API endpoint. Credentials are stored in this local app configuration.", "muted", True))

        self.steps = QHBoxLayout()
        self.step_labels = []
        for n, title in enumerate(("01  Type", "02  Details", "03  Connection")):
            chip = QLabel(title)
            chip.setObjectName("SectionLabel")
            self.steps.addWidget(chip)
            self.step_labels.append(chip)
        root.addLayout(self.steps)

        self.kind = QComboBox()
        self.kind.addItem("Mobile Money", "Mobile Money")
        self.kind.addItem("Online Banking", "Online Banking")
        self.kind.addItem("Database", "Databases")
        self.kind.addItem("HTTP API", "APIs")
        self.kind.addItem("Other", "Other")
        self.name = QComboBox(); self.name.setEditable(True)
        self.name.lineEdit().setPlaceholderText("Choose a provider or enter a custom integration name")
        self.icon = QLineEdit(); self.icon.setPlaceholderText("Optional icon URL or local icon key")
        self.use_icon = QCheckBox("Use a custom icon")
        self.use_icon.toggled.connect(self.icon.setEnabled)
        self.icon.setEnabled(False)
        self.description = QLineEdit(); self.description.setPlaceholderText("What does this integration connect to?")
        self.db_type = QComboBox(); self.db_type.addItems(["PostgreSQL", "MySQL", "SQLite", "MongoDB", "Supabase", "Other database"])
        self.db_url = QLineEdit(); self.db_url.setPlaceholderText("postgresql://user:password@host:5432/database")
        self.endpoint = QLineEdit(); self.endpoint.setPlaceholderText("https://api.example.com/v1/resource")
        self.method = QComboBox(); self.method.addItems(["GET", "POST", "PUT", "PATCH", "DELETE"])
        self.auth = QComboBox(); self.auth.addItems(["None", "Bearer token", "API key", "Basic authentication"])
        self.auth_value = QLineEdit(); self.auth_value.setPlaceholderText("Token / API key / credentials")
        self.headers = QPlainTextEdit(); self.headers.setPlaceholderText('{\n  "Content-Type": "application/json"\n}')
        self.headers.setMaximumHeight(90)
        self.body = QPlainTextEdit(); self.body.setPlaceholderText('{\n  "amount": 1000,\n  "currency": "MWK"\n}')
        self.body.setMaximumHeight(100)

        self.pages = QVBoxLayout()
        self.page1 = QWidget(); f1 = QFormLayout(self.page1); f1.addRow("Integration type", self.kind)
        self.page2 = QWidget(); f2 = QFormLayout(self.page2); f2.addRow("Name", self.name); f2.addRow("Description", self.description); f2.addRow("Custom icon", self.use_icon); f2.addRow("Icon", self.icon)
        self.page3 = QWidget(); connection_layout = QVBoxLayout(self.page3)
        self.database_fields = QWidget(); database_form = QFormLayout(self.database_fields)
        database_form.addRow("Database engine", self.db_type)
        database_form.addRow("Database URL", self.db_url)
        self.api_fields = QWidget(); api_form = QFormLayout(self.api_fields)
        api_form.addRow("Endpoint URL", self.endpoint)
        api_form.addRow("HTTP method", self.method)
        api_form.addRow("Authentication", self.auth)
        api_form.addRow("Auth value", self.auth_value)
        api_form.addRow("Headers (JSON)", self.headers)
        api_form.addRow("Request body (JSON)", self.body)
        connection_layout.addWidget(self.database_fields)
        connection_layout.addWidget(self.api_fields)
        self.pages.addWidget(self.page1); self.pages.addWidget(self.page2); self.pages.addWidget(self.page3)
        root.addLayout(self.pages, 1)
        self._update_connection_fields()
        self.kind.currentIndexChanged.connect(self._update_connection_fields)

        actions = QHBoxLayout()
        self.back = IconButton("arrow-left", "Back", "outline", 13); self.back.clicked.connect(self._back)
        self.next = IconButton("arrow-right", "Continue", "primary", 13); self.next.clicked.connect(self._next)
        self.save = IconButton("check", "Save integration", "primary", 13); self.save.clicked.connect(self._save)
        actions.addWidget(self.back); actions.addStretch(); actions.addWidget(self.next); actions.addWidget(self.save)
        root.addLayout(actions)
        self._step = 0; self._show_step()

    def _update_connection_fields(self):
        category = self.kind.currentData()
        choices = {
            "Mobile Money": ["TNM Mpamba", "Airtel Money", "Other mobile money provider"],
            "Online Banking": ["National Bank of Malawi", "FDH Bank", "Standard Bank", "Other bank"],
            "Databases": ["PostgreSQL", "MySQL", "SQLite", "MongoDB", "Supabase", "Other database"],
            "APIs": ["Custom HTTP API", "Webhook API", "Other API"],
            "Other": ["Custom integration"],
        }.get(category, ["Custom integration"])
        previous = self.name.currentText()
        self.name.clear(); self.name.addItems(choices)
        if previous and previous not in choices: self.name.setCurrentText(previous)
        is_db = category == "Databases"
        self.database_fields.setVisible(is_db)
        self.api_fields.setVisible(not is_db)

    def _show_step(self):
        for i, w in enumerate((self.page1, self.page2, self.page3)): w.setVisible(i == self._step)
        self.back.setVisible(self._step > 0); self.next.setVisible(self._step < 2); self.save.setVisible(self._step == 2)
        for i, chip in enumerate(self.step_labels): chip.setStyleSheet("font-weight:700;" if i == self._step else "opacity:0.6;")

    def _back(self): self._step = max(0, self._step - 1); self._show_step()
    def _next(self):
        if self._step == 1 and not self.name.currentText().strip():
            QMessageBox.warning(self, "Name required", "Enter a name for this integration."); return
        self._step = min(2, self._step + 1); self._show_step()

    def _save(self):
        if not self.name.currentText().strip():
            QMessageBox.warning(self, "Name required", "Enter a name for this integration."); self._step = 1; self._show_step(); return
        kind = self.kind.currentData()
        data = {"id": "custom_" + uuid.uuid4().hex[:12],
                "name": self.name.currentText().strip(), "category": kind,
                "description": self.description.text().strip() or "Custom integration",
                "icon": self.icon.text().strip() if self.use_icon.isChecked() else "",
                "database_type": self.db_type.currentText() if kind == "Databases" else "",
                "database_url": self.db_url.text().strip() if kind == "Databases" else "",
                "endpoint": self.endpoint.text().strip() if kind != "Databases" else "",
                "method": self.method.currentText(), "auth_type": self.auth.currentText(),
                "auth_value": self.auth_value.text(), "headers": self.headers.toPlainText(),
                "body": self.body.toPlainText()}
        if kind == "Databases" and not data["database_url"]:
            QMessageBox.warning(self, "Database URL required", "Enter a database connection URL."); return
        if kind != "Databases" and not data["endpoint"]:
            QMessageBox.warning(self, "Endpoint required", "Enter the online system's HTTP endpoint."); return
        try:
            json.loads(data["headers"] or "{}")
            json.loads(data["body"] or "{}")
        except json.JSONDecodeError as exc:
            QMessageBox.warning(self, "Invalid JSON", str(exc)); return
        self.result_data = data
        self.accept()


class IntegrationCard(Card):
    def __init__(self, it, custom=False, on_manage=None):
        super().__init__(16, 10)
        self.it, self.connected, self.custom = it, bool(getattr(it, "connected", False)), custom
        self.on_manage = on_manage
        self.setMinimumHeight(176)
        top = QHBoxLayout(); top.setSpacing(12)
        ic = QLabel(); ic.setPixmap(node_pixmap(it.key, 44)); ic.setFixedSize(44, 44); top.addWidget(ic)
        c = QVBoxLayout(); c.setSpacing(1); c.addWidget(label(it.name, "h2")); c.addWidget(label(it.category, "caption")); top.addLayout(c, 1)
        self.badge = Badge("Configured", "ok"); top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top); self.body.addWidget(label(it.desc, "muted", True)); self.body.addStretch()
        self.btn = IconButton("settings" if custom else "plus", "Manage" if custom else "Connect", "outline", 13)
        self.btn.clicked.connect(self._manage); self.body.addWidget(self.btn); self._sync()
    def _manage(self):
        if self.custom and self.on_manage: self.on_manage(self.it)
        else: self.connected = not self.connected; self._sync()
    def _sync(self):
        self.badge.setVisible(self.connected); self.btn.setText("Manage" if self.connected or self.custom else "Connect")


class MarketplacePage(QWidget):
    def __init__(self):
        super().__init__(); self.custom_items = self._load_custom()
        inner = QWidget(); col = QVBoxLayout(inner); col.setContentsMargins(32, 28, 32, 32); PageMargins(self, col); col.setSpacing(18)
        head = PageHeader("Integrations", "Connect mobile money, online banking, databases and API-based online systems.")
        add = IconButton("plus", "Add integration", "primary", 14); add.clicked.connect(self._add_integration); head.add_action(add); col.addWidget(head)
        bar = QHBoxLayout(); self.filter_bar = bar; bar.setSpacing(12)
        self.search = QLineEdit(placeholderText="Search integrations…"); self.search.setMinimumWidth(180); self.search.setMaximumWidth(300); self.search.textChanged.connect(self._apply); bar.addWidget(self.search)
        self.chips = Chips(["All"] + [c for c in CATEGORIES if c != "Core"] + ["Other"], "All")
        self.chips.changed.connect(lambda _: self._apply())
        self.chip_scroll = QScrollArea(); self.chip_scroll.setWidgetResizable(False); self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame); self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded); self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); self.chips.setFixedSize(self.chips.sizeHint()); self.chip_scroll.setWidget(self.chips); self.chip_scroll.setFixedHeight(self.chips.sizeHint().height()+4); bar.addWidget(self.chip_scroll, 1); bar.addStretch(); col.addLayout(bar)
        self.grid = QGridLayout(); self.grid.setSpacing(16); col.addLayout(self.grid); col.addStretch()
        self.cards = [IntegrationCard(i) for i in CATALOG.values() if not i.core]
        self.custom_cards = [self._custom_card(i) for i in self.custom_items]
        self._visible = self.cards + self.custom_cards; self._cols = 3; self._layout()
        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.addWidget(scrolled(inner))
    def _load_custom(self):
        try: return json.loads(_connections_path().read_text(encoding="utf-8"))
        except (OSError, ValueError): return []
    def _save_custom(self): _connections_path().write_text(json.dumps(self.custom_items, indent=2), encoding="utf-8")
    def _as_integration(self, d): return Integration(d["id"], d["name"], d["category"], d["description"], "#64748b", d["name"][:2].upper())
    def _custom_card(self, d): return IntegrationCard(self._as_integration(d), True, self._manage_custom)
    def _add_integration(self):
        dlg = AddIntegrationDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_data:
            self.custom_items.append(dlg.result_data); self._save_custom(); self.custom_cards.append(self._custom_card(dlg.result_data)); self._apply()
    def _manage_custom(self, item):
        data = next((x for x in self.custom_items if x["id"] == item.key), None)
        if not data: return
        details = (f"Type: {data['category']}\n" + (f"Database: {data['database_type']}\nURL: {data['database_url']}" if data['category']=="Databases" else f"{data['method']} {data['endpoint']}\nAuthentication: {data['auth_type']}"))
        QMessageBox.information(self, data["name"], details + "\n\nConnection settings are saved locally. Use the HTTP Request workflow node to execute API calls.")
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
