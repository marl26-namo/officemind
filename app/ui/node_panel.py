"""Side panel shown when a node is clicked on the canvas.

What it shows depends on the node's profile (see ``services/node_config.py``): integration
connection + endpoints, an HTTP request, schedule, conditions, approvers, agent rules, ...
Every edit is written straight into ``node.config`` and saved with the ``.flow`` file.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from ..data import sample
from ..data.integrations import CATALOG
from ..services import node_config as nc
from ..services.integrations import INTEGRATION_TYPES
from .connection_dialog import ConnectionDialog
from .icons import node_pixmap
from .pages.agents_dialogs import RoutinesEditor
from .pages.integration_dialog import TypeForm
from .theme import theme
from .widgets import Chips, IconButton, divider, label, scrolled


def _combo(options, current=None) -> QComboBox:
    box = QComboBox()
    for o in options:
        label_, data = (o if isinstance(o, tuple) else (o, o))
        box.addItem(label_, data)
    if current is not None:
        i = box.findData(current)
        box.setCurrentIndex(max(0, i))
    return box


def _column(spacing: int = 8, margins=(0, 0, 0, 0)) -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    col = QVBoxLayout(w)
    col.setContentsMargins(*margins)
    col.setSpacing(spacing)
    return w, col


def _field(caption: str, widget: QWidget, hint: str = "") -> QWidget:
    w, col = _column(3)
    col.addWidget(label(caption, "caption"))
    col.addWidget(widget)
    if hint:
        col.addWidget(label(hint, "caption", True))
    return w


def _wire(widget: QWidget, slot) -> None:
    """Call ``slot`` whenever this input changes."""
    if isinstance(widget, QComboBox):
        widget.currentIndexChanged.connect(lambda *_: slot())
    elif isinstance(widget, QLineEdit):
        widget.textChanged.connect(lambda *_: slot())
    elif isinstance(widget, QPlainTextEdit):
        widget.textChanged.connect(slot)
    elif isinstance(widget, QSpinBox):
        widget.valueChanged.connect(lambda *_: slot())
    elif isinstance(widget, QCheckBox):
        widget.toggled.connect(lambda *_: slot())


class RowsEditor(QWidget):
    """A list of rows with 'Add' and remove buttons: the building block for every
    "add field" list (query, headers, body fields, conditions, approvers, rules, times)."""
    changed = Signal()

    def __init__(self, columns: list[tuple], add_text: str = "Add field", empty: str = ""):
        super().__init__()
        self.columns = columns          # (key, kind, placeholder, options, stretch)
        self._rows: list[tuple[QWidget, dict]] = []
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self._empty = label(empty, "caption", True) if empty else None
        if self._empty:
            col.addWidget(self._empty)
        self._holder, self._rows_layout = _column(6)
        col.addWidget(self._holder)
        add = QPushButton("+  " + add_text)
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(lambda: self.add_row())
        col.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)

    def add_row(self, values: dict | None = None) -> None:
        values = values or {}
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        widgets: dict[str, QWidget] = {}
        for spec in self.columns:
            key, kind, placeholder, options = spec[:4]
            stretch = spec[4] if len(spec) > 4 else 1
            if kind == "combo":
                w = _combo(options, values.get(key, options[0][1] if isinstance(options[0], tuple) else options[0]))
            else:
                w = QLineEdit(str(values.get(key, "")))
                w.setPlaceholderText(placeholder)
            _wire(w, self._emit)
            widgets[key] = w
            line.addWidget(w, stretch)
        remove = IconButton("x", "", "icon", 14, "Remove")
        remove.setFixedSize(26, 26)
        remove.clicked.connect(lambda: self._remove(row))
        line.addWidget(remove)
        self._rows.append((row, widgets))
        self._rows_layout.addWidget(row)
        self._refresh()
        self._emit()

    def _remove(self, row: QWidget) -> None:
        self._rows = [(r, w) for r, w in self._rows if r is not row]
        row.setParent(None)
        row.deleteLater()
        self._refresh()
        self._emit()

    def _refresh(self) -> None:
        if self._empty:
            self._empty.setVisible(not self._rows)

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    def get(self) -> list[dict]:
        out = []
        for _row, widgets in self._rows:
            item = {}
            for key, w in widgets.items():
                item[key] = w.currentData() if isinstance(w, QComboBox) else w.text().strip()
            out.append(item)
        return out

    def set(self, rows: list[dict]) -> None:
        self._quiet = True
        for row, _w in list(self._rows):
            row.setParent(None)
            row.deleteLater()
        self._rows = []
        for r in rows:
            self.add_row(r)
        self._refresh()
        self._quiet = False


# --------------------------------------------------------------- endpoint form
class EndpointEditor(QWidget):
    """One HTTP request. Used by the HTTP Request node and by every integration endpoint."""
    changed = Signal()

    def __init__(self, relative: bool):
        super().__init__()
        self._id = nc.new_endpoint()["id"]
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Endpoint name, e.g. Collect payment")
        self.method = _combo(nc.METHODS)
        self.method.setFixedWidth(96)
        self.url = QLineEdit()
        self.url.setPlaceholderText("/collections/request  (added to the base URL)" if relative
                                    else "https://api.example.com/v1/items/{{id}}")
        if not relative:
            self.name.hide()
        else:
            col.addWidget(_field("Name", self.name))
        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(self.method)
        line.addWidget(self.url, 1)
        col.addLayout(line)
        col.addWidget(label("Use {{field}} to insert data from earlier steps.", "caption", True))

        self.sections = Chips(["Auth", "Query", "Headers", "Body", "Options"], "Body", "chip")
        col.addWidget(self.sections)
        self.stack = QStackedWidget()
        col.addWidget(self.stack)

        # auth
        w, c = _column(8)
        self.auth = _combo(nc.AUTH_MODES if relative else nc.AUTH_MODES[1:])
        c.addWidget(_field("Authentication", self.auth,
                           "Inherit uses the connection settings." if relative else ""))
        self.token = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="Paste token")
        self.username = QLineEdit(placeholderText="Username")
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="Password")
        self.header = QLineEdit(placeholderText="X-API-Key")
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="Paste key")
        self._auth_rows = {
            "Bearer token": [_field("Bearer token", self.token)],
            "Basic": [_field("Username", self.username), _field("Password", self.password)],
            "API key": [_field("Header name", self.header), _field("API key", self.key)],
        }
        for rows in self._auth_rows.values():
            for r in rows:
                c.addWidget(r)
        c.addStretch(1)
        self.stack.addWidget(w)
        # query / headers
        self.query = RowsEditor([("key", "text", "name", None), ("value", "text", "value or {{field}}", None)],
                                "Add query parameter", "No query parameters.")
        self.headers = RowsEditor([("key", "text", "Header", None), ("value", "text", "Value", None)],
                                  "Add header", "No extra headers.")
        self.stack.addWidget(self.query)
        self.stack.addWidget(self.headers)
        # body
        w, c = _column(8)
        self.body_mode = _combo(nc.BODY_MODES)
        c.addWidget(_field("Body", self.body_mode))
        self.fields = RowsEditor([("key", "text", "field", None, 3), ("type", "combo", "", nc.FIELD_TYPES, 2),
                                  ("value", "text", "value or {{field}}", None, 3)],
                                 "Add field", "No body fields yet.")
        self.raw = QPlainTextEdit()
        self.raw.setPlaceholderText('{\n  "amount": "{{amount}}"\n}')
        self.raw.setMinimumHeight(110)
        c.addWidget(self.fields)
        c.addWidget(self.raw)
        c.addStretch(1)
        self.stack.addWidget(w)
        # options
        w, c = _column(8)
        self.timeout = QSpinBox(minimum=1, maximum=600, suffix=" s")
        self.retries = QSpinBox(minimum=0, maximum=10)
        self.codes = QLineEdit(placeholderText="200-299")
        self.save_as = QLineEdit(placeholderText="payment  →  use as {{payment.id}} later")
        for cap, wd in (("Timeout", self.timeout), ("Retries on failure", self.retries),
                        ("Treat as success", self.codes), ("Save response as", self.save_as)):
            c.addWidget(_field(cap, wd))
        c.addStretch(1)
        self.stack.addWidget(w)

        self.sections.changed.connect(
            lambda t: self.stack.setCurrentIndex(["Auth", "Query", "Headers", "Body", "Options"].index(t)))
        self.stack.setCurrentIndex(3)
        self.auth.currentIndexChanged.connect(self._show_modes)
        self.body_mode.currentIndexChanged.connect(self._show_modes)
        for wd in (self.name, self.method, self.url, self.auth, self.token, self.username, self.password,
                   self.header, self.key, self.body_mode, self.raw, self.timeout, self.retries,
                   self.codes, self.save_as):
            _wire(wd, self._emit)
        for ed in (self.query, self.headers, self.fields):
            ed.changed.connect(self._emit)
        self._show_modes()

    def _show_modes(self) -> None:
        mode = self.auth.currentData()
        for m, rows in self._auth_rows.items():
            for r in rows:
                r.setVisible(m == mode)
        body = self.body_mode.currentData()
        self.fields.setVisible(body in ("Fields", "Form"))
        self.raw.setVisible(body == "Raw JSON")

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    def get(self) -> dict:
        return {
            "id": self._id, "name": self.name.text().strip(), "method": self.method.currentData(),
            "url": self.url.text().strip(),
            "auth": {"mode": self.auth.currentData(), "token": self.token.text(),
                     "username": self.username.text(), "password": self.password.text(),
                     "header": self.header.text() or "X-API-Key", "key": self.key.text()},
            "query": self.query.get(), "headers": self.headers.get(),
            "body_mode": self.body_mode.currentData(), "body": self.fields.get(),
            "raw": self.raw.toPlainText(), "timeout": self.timeout.value(),
            "retries": self.retries.value(), "success_codes": self.codes.text().strip() or "200-299",
            "save_as": self.save_as.text().strip(),
        }

    def set(self, ep: dict) -> None:
        self._quiet = True
        self._id = ep.get("id") or self._id
        self.name.setText(ep.get("name", ""))
        self.method.setCurrentIndex(max(0, self.method.findData(ep.get("method", "GET"))))
        self.url.setText(ep.get("url", ""))
        a = ep.get("auth", {})
        self.auth.setCurrentIndex(max(0, self.auth.findData(a.get("mode", "Inherit"))))
        self.token.setText(a.get("token", ""))
        self.username.setText(a.get("username", ""))
        self.password.setText(a.get("password", ""))
        self.header.setText(a.get("header", "X-API-Key"))
        self.key.setText(a.get("key", ""))
        self.query.set(ep.get("query", []))
        self.headers.set(ep.get("headers", []))
        self.body_mode.setCurrentIndex(max(0, self.body_mode.findData(ep.get("body_mode", "None"))))
        self.fields.set(ep.get("body", []))
        self.raw.setPlainText(ep.get("raw", ""))
        self.timeout.setValue(int(ep.get("timeout", 30)))
        self.retries.setValue(int(ep.get("retries", 0)))
        self.codes.setText(ep.get("success_codes", "200-299"))
        self.save_as.setText(ep.get("save_as", ""))
        self._show_modes()
        self._quiet = False


class EndpointsEditor(QWidget):
    """The endpoints (steps) of an integration node: pick, add, duplicate, remove."""
    changed = Signal()

    def __init__(self, key: str):
        super().__init__()
        self.key = key
        self._eps: list[dict] = []
        self._current = -1
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        self.run_mode = _combo(["Selected endpoint only", "All endpoints, in order"])
        col.addWidget(_field("This step runs", self.run_mode,
                             "Use 'in order' to chain several calls, e.g. collect payment, then check status."))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.picker = QComboBox()
        self.picker.currentIndexChanged.connect(self._select)
        row.addWidget(self.picker, 1)
        for text, tip, fn in (("+", "Add endpoint", self._add), ("⧉", "Duplicate", self._dup),
                              ("−", "Remove", self._remove)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(34)
            b.clicked.connect(fn)
            row.addWidget(b)
        col.addLayout(row)
        presets = [p[0] for p in nc.preset_endpoints(key)]
        self.preset = _combo(["Add from template…"] + presets)
        self.preset.activated.connect(self._add_preset)
        col.addWidget(self.preset)
        self.editor = EndpointEditor(relative=True)
        self.editor.changed.connect(self._edited)
        col.addWidget(self.editor)
        self.run_mode.currentIndexChanged.connect(self._emit)

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    def _reload_picker(self, index: int) -> None:
        self._quiet = True
        self.picker.clear()
        for ep in self._eps:
            self.picker.addItem(f"{ep.get('method', 'GET')}  {ep.get('name') or 'Untitled'}")
        self.picker.setCurrentIndex(index)
        self._current = index
        self.editor.setEnabled(index >= 0)
        if index >= 0:
            self.editor.set(self._eps[index])
        self._quiet = False

    def _select(self, index: int) -> None:
        if self._quiet or index < 0:
            return
        self._current = index
        self._quiet = True
        self.editor.set(self._eps[index])
        self._quiet = False
        self._emit()

    def _edited(self) -> None:
        if self._quiet or not 0 <= self._current < len(self._eps):
            return
        self._eps[self._current] = self.editor.get()
        ep = self._eps[self._current]
        self._quiet = True
        self.picker.setItemText(self._current, f"{ep['method']}  {ep['name'] or 'Untitled'}")
        self._quiet = False
        self._emit()

    def _insert(self, ep: dict) -> None:
        self._eps.append(ep)
        self._reload_picker(len(self._eps) - 1)
        self._emit()

    def _add(self) -> None:
        self._insert(nc.new_endpoint(f"Endpoint {len(self._eps) + 1}"))

    def _add_preset(self, index: int) -> None:
        if index <= 0:
            return
        name = self.preset.currentText()
        self.preset.setCurrentIndex(0)
        self._insert(nc.endpoint_from_preset(self.key, name) or nc.new_endpoint(name))

    def _dup(self) -> None:
        if 0 <= self._current < len(self._eps):
            ep = copy.deepcopy(self._eps[self._current])
            ep["id"] = nc.new_endpoint()["id"]
            ep["name"] = (ep.get("name") or "Endpoint") + " copy"
            self._insert(ep)

    def _remove(self) -> None:
        if 0 <= self._current < len(self._eps):
            del self._eps[self._current]
            self._reload_picker(min(self._current, len(self._eps) - 1))
            self._emit()

    def get(self) -> dict:
        active = self._eps[self._current]["id"] if 0 <= self._current < len(self._eps) else ""
        return {"endpoints": copy.deepcopy(self._eps), "active_endpoint": active,
                "run_mode": self.run_mode.currentData()}

    def set(self, cfg: dict) -> None:
        self._quiet = True
        self._eps = copy.deepcopy(cfg.get("endpoints", []))
        self.run_mode.setCurrentIndex(max(0, self.run_mode.findData(cfg.get("run_mode", "Selected endpoint only"))))
        index = next((i for i, e in enumerate(self._eps) if e["id"] == cfg.get("active_endpoint")),
                     0 if self._eps else -1)
        self._reload_picker(index)
        self._quiet = False


# --------------------------------------------------------------------- panel
class NodePanel(QFrame):
    """Right-hand settings panel for the clicked node."""
    changed = Signal(object)
    closed = Signal()

    def __init__(self):
        super().__init__(objectName="SidePanel")
        self.setFixedWidth(420)
        self.node = None
        self._loading = False
        self._getters: list = []
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(0)
        self._body: QWidget | None = None
        self.connections = None          # ConnectionStore, set by the builder

    # ---- lifecycle
    def open_node(self, node) -> None:
        self.node = node
        self._loading = True
        if self._body is not None:
            self._outer.removeWidget(self._body)
            self._body.deleteLater()
        self._getters = []
        node.config = nc.ensure_config(node.key, node.config, node.subtitle if node.key not in CATALOG
                                       or not CATALOG[node.key].core else "")
        self._body = self._build(node)
        self._outer.addWidget(self._body)
        self._loading = False
        self._commit(initial=True)
        self.show()

    def close_panel(self) -> None:
        self.node = None
        self.hide()
        self.closed.emit()

    def node_removed(self) -> None:
        if self.node is not None and self.node.scene() is None:
            self.close_panel()

    # ---- building
    def _build(self, node) -> QWidget:
        profile = nc.profile_for(node.key)
        cfg = node.config
        root = QWidget()
        col = QVBoxLayout(root)
        col.setContentsMargins(18, 16, 18, 10)
        col.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(node_pixmap(node.key, 34))
        head.addWidget(icon)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title = QLineEdit(node.name)
        self.title.setPlaceholderText("Node name")
        self.title.textChanged.connect(self._on_edit)
        titles.addWidget(self.title)
        titles.addWidget(label(self._kind_text(node, profile), "caption"))
        head.addLayout(titles, 1)
        close = IconButton("x", "", "icon", 16, "Close")
        close.setFixedSize(30, 30)
        close.clicked.connect(self.close_panel)
        head.addWidget(close)
        col.addLayout(head)

        pages: list[tuple[str, QWidget]] = []
        add = lambda name, widget: pages.append((name, widget))      # noqa: E731
        getattr(self, f"_page_{profile}")(node, cfg, add)
        names = [n for n, _ in pages]
        stack = QStackedWidget()
        for _n, w in pages:
            holder, hc = _column(10, (0, 6, 4, 6))
            hc.addWidget(w)
            hc.addStretch(1)
            stack.addWidget(scrolled(holder))
        if len(pages) > 1:
            chips = Chips(names, names[0])
            chips.changed.connect(lambda t: stack.setCurrentIndex(names.index(t)))
            col.addWidget(chips)
        col.addWidget(divider())
        col.addWidget(stack, 1)
        self.problem_label = label("", "caption", True)
        col.addWidget(self.problem_label)
        return root

    @staticmethod
    def _kind_text(node, profile: str) -> str:
        it = CATALOG.get(node.key)
        kind = {"integration": "Integration", "database": "Database", "http": "HTTP request",
                "webhook": "Webhook trigger", "schedule": "Schedule trigger", "if": "Conditions",
                "approval": "Wait for approval", "agent": "Agent rules", "code": "Code",
                "manual": "Manual trigger"}[profile]
        return f"{kind}  ·  {it.name}" if it and profile in ("integration", "database") else kind

    def _track(self, getter) -> None:
        self._getters.append(getter)

    def _watch(self, *widgets) -> None:
        for w in widgets:
            if isinstance(w, (RowsEditor, EndpointEditor, EndpointsEditor, RoutinesEditor)):
                w.changed.connect(self._on_edit)
            else:
                _wire(w, self._on_edit)

    # ---- pages
    def _page_integration(self, node, cfg, add) -> None:
        it = CATALOG.get(node.key)
        kind = nc.integration_type(node.key)
        add("Connection", self._connection_page(node, cfg, kind, it))
        if nc.has_endpoints(node.key):
            ed = EndpointsEditor(node.key)
            ed.set(cfg)
            self._watch(ed)
            self._track(ed.get)
            add("Endpoints", ed)

    def _connection_page(self, node, cfg, kind, it) -> QWidget:
        w, col = _column(10)
        if it is not None and it.dynamic:
            col.addWidget(label("These settings come from the integration you added on the "
                                "Integrations page. Edit them there to change them for every workflow.",
                                "caption", True))
            col.addWidget(_field("Type", QLabel(it.kind or kind)))
            col.addWidget(_field("Server", QLabel(it.url or "—")))
            return w
        if kind not in INTEGRATION_TYPES or self.connections is None:
            return w
        col.addWidget(label(INTEGRATION_TYPES[kind].hint, "caption", True))
        store = self.connections
        pick = QComboBox()
        new_btn, edit_btn = QPushButton("New"), QPushButton("Edit")
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(pick, 1)
        row.addWidget(new_btn)
        row.addWidget(edit_btn)
        holder = QWidget()
        holder.setLayout(row)

        def fill(select: str = "") -> None:
            pick.blockSignals(True)
            pick.clear()
            pick.addItem("Choose a connection…", "")
            for rec in store.list(kind):
                pick.addItem(rec["name"], rec["id"])
            pick.setCurrentIndex(max(0, pick.findData(select or cfg.get("connection_id", ""))))
            pick.blockSignals(False)
            edit_btn.setEnabled(bool(pick.currentData()))

        def open_dialog(existing=None, preset=None):
            dlg = ConnectionDialog(store, kind, self, existing, it.name if it else kind, preset)
            if dlg.exec():
                fill("" if dlg.deleted else dlg.saved["id"])
                self._on_edit()

        pick.currentIndexChanged.connect(lambda *_: (edit_btn.setEnabled(bool(pick.currentData())), self._on_edit()))
        new_btn.clicked.connect(lambda: open_dialog(preset={"engine": nc._ENGINE[node.key]}
                                                    if node.key in nc._ENGINE else None))
        edit_btn.clicked.connect(lambda: open_dialog(store.get(pick.currentData())))
        fill()
        col.addWidget(_field("Connection", holder,
                             "Keys and secrets are kept once in the credential vault, not in this workflow."))
        legacy = cfg.get("connection")
        if legacy and not cfg.get("connection_id"):
            note = QPushButton("Save this node's older settings as a connection")
            note.clicked.connect(lambda: open_dialog(preset=legacy))
            col.addWidget(note)
        self._track(lambda: {"connection_id": pick.currentData() or ""})
        return w

    def _page_database(self, node, cfg, add) -> None:
        self._connection_into(node, cfg, add)
        w, col = _column(10)
        op = _combo(["Select", "Insert", "Update", "Delete", "Custom SQL / command"], cfg.get("operation"))
        query = QPlainTextEdit(cfg.get("query", ""))
        query.setPlaceholderText("SELECT * FROM invoices WHERE status = :status")
        query.setMinimumHeight(140)
        params = RowsEditor([("key", "text", "parameter", None), ("value", "text", "value or {{field}}", None)],
                            "Add parameter", "Use :name in the query, then give it a value here.")
        params.set(cfg.get("params", []))
        col.addWidget(_field("Operation", op))
        col.addWidget(_field("Query", query))
        col.addWidget(_field("Parameters", params))
        self._watch(op, query, params)
        self._track(lambda: {"operation": op.currentData(), "query": query.toPlainText(), "params": params.get()})
        add("Query", w)

    def _connection_into(self, node, cfg, add) -> None:
        add("Connection", self._connection_page(node, cfg, nc.integration_type(node.key), CATALOG.get(node.key)))

    def _page_http(self, node, cfg, add) -> None:
        ed = EndpointEditor(relative=False)
        ed.set(cfg)
        ed.name.hide()
        self._watch(ed)
        self._track(ed.get)
        add("Request", ed)

    def _page_webhook(self, node, cfg, add) -> None:
        w, col = _column(10)
        path = QLineEdit(cfg.get("path", ""))
        methods = {m: QCheckBox(m) for m in ("GET", "POST", "PUT", "PATCH", "DELETE")}
        row = QHBoxLayout()
        for m, box in methods.items():
            box.setChecked(m in cfg.get("methods", ["POST"]))
            row.addWidget(box)
        row_w = QWidget()
        row_w.setLayout(row)
        secret = QLineEdit(cfg.get("secret", ""), echoMode=QLineEdit.EchoMode.Password)
        respond = _combo(["Immediately", "When the workflow finishes"], cfg.get("respond"))
        code = QSpinBox(minimum=100, maximum=599)
        code.setValue(int(cfg.get("response_code", 200)))
        col.addWidget(_field("Receiving path", path, "Systems send their request to this path on your OfficeMind address."))
        col.addWidget(_field("Accepted methods", row_w))
        col.addWidget(_field("Signing secret (optional)", secret, "Requests without a matching signature are rejected."))
        col.addWidget(_field("Respond", respond))
        col.addWidget(_field("Response status", code))
        self._watch(path, secret, respond, code, *methods.values())
        self._track(lambda: {"path": path.text().strip(), "secret": secret.text(),
                             "methods": [m for m, b in methods.items() if b.isChecked()],
                             "respond": respond.currentData(), "response_code": code.value()})
        add("Trigger", w)

    def _page_schedule(self, node, cfg, add) -> None:
        w, col = _column(10)
        mode = _combo(nc.SCHEDULE_MODES, cfg.get("mode"))
        every = QSpinBox(minimum=1, maximum=1440)
        every.setValue(int(cfg.get("every", 1)))
        times = RowsEditor([("time", "text", "HH:MM, e.g. 08:00", None)], "Add time")
        times.set([{"time": t} for t in cfg.get("times", [])])
        days_row = QHBoxLayout()
        days = {}
        for d in nc.WEEKDAYS:
            days[d] = QCheckBox(d)
            days[d].setChecked(d in cfg.get("days", []))
            days_row.addWidget(days[d])
        days_w = QWidget()
        days_w.setLayout(days_row)
        dom = QSpinBox(minimum=1, maximum=31)
        dom.setValue(int(cfg.get("day_of_month", 1)))
        cron = QLineEdit(cfg.get("cron", ""))
        cron.setPlaceholderText("min hour day month weekday")
        tz = QLineEdit(cfg.get("timezone", "Africa/Blantyre"))
        start = QLineEdit(cfg.get("start", ""), placeholderText="YYYY-MM-DD (optional)")
        end = QLineEdit(cfg.get("end", ""), placeholderText="YYYY-MM-DD (optional)")
        skip = QCheckBox("Skip a run if the previous one is still going")
        skip.setChecked(bool(cfg.get("skip_if_running", True)))
        retry = QSpinBox(minimum=0, maximum=10)
        retry.setValue(int(cfg.get("retry_failed", 0)))
        f_mode, f_every = _field("Repeat", mode), _field("Every (number)", every)
        f_times, f_days = _field("Times of day", times), _field("Weekdays", days_w)
        f_dom, f_cron = _field("Day of month", dom), _field("Cron expression", cron)
        for f in (f_mode, f_every, f_times, f_days, f_dom, f_cron, _field("Time zone", tz),
                  _field("Starts on", start), _field("Ends on", end), skip, _field("Retry a failed run", retry)):
            col.addWidget(f)

        def show():
            m = mode.currentData()
            f_every.setVisible(m.startswith("Every"))
            f_times.setVisible(m in ("Daily", "Weekly", "Monthly"))
            f_days.setVisible(m == "Weekly")
            f_dom.setVisible(m == "Monthly")
            f_cron.setVisible(m == "Cron expression")
        mode.currentIndexChanged.connect(show)
        show()
        self._watch(mode, every, times, dom, cron, tz, start, end, skip, retry, *days.values())
        self._track(lambda: {"mode": mode.currentData(), "every": every.value(),
                             "times": [r["time"] for r in times.get() if r["time"]],
                             "days": [d for d, b in days.items() if b.isChecked()],
                             "day_of_month": dom.value(), "cron": cron.text().strip(),
                             "timezone": tz.text().strip(), "start": start.text().strip(),
                             "end": end.text().strip(), "skip_if_running": skip.isChecked(),
                             "retry_failed": retry.value()})
        add("Schedule", w)

    def _page_if(self, node, cfg, add) -> None:
        w, col = _column(10)
        combine = _combo([("All conditions must match (AND)", "AND"), ("Any condition can match (OR)", "OR")],
                         cfg.get("combine"))
        rules = RowsEditor([("left", "text", "{{amount}}", None, 3), ("op", "combo", "", nc.OPERATORS, 3),
                            ("right", "text", "value", None, 2)], "Add condition")
        rules.set(cfg.get("rules", []))
        col.addWidget(_field("Match", combine))
        col.addWidget(_field("Conditions", rules,
                             "Matching items leave by the 'true' output, the rest by 'false'."))
        self._watch(combine, rules)
        self._track(lambda: {"combine": combine.currentData(), "rules": rules.get()})
        add("Conditions", w)

    def _page_approval(self, node, cfg, add) -> None:
        w, col = _column(10)
        agents = [(f"{a['name']}  →  {sample.employee(a['employee_id']).get('name', '?')}", a["id"])
                  for a in sample.AGENTS]
        rows = RowsEditor([("agent_id", "combo", "", agents, 1)], "Add approver agent",
                          "No approvers yet. Each agent forwards the request to the employee it works for.")
        rows.set([{"agent_id": a} for a in cfg.get("approvers", [])])
        mode = _combo(nc.APPROVAL_MODES, cfg.get("mode"))
        message = QPlainTextEdit(cfg.get("message", ""))
        message.setMaximumHeight(80)
        hours = QSpinBox(minimum=1, maximum=720, suffix=" h")
        hours.setValue(int(cfg.get("timeout_hours", 24)))
        on_timeout = _combo(nc.TIMEOUT_ACTIONS, cfg.get("on_timeout"))
        via = _combo(["In app", "Email", *[i.name for i in CATALOG.values() if i.kind == "Messaging channel"]], cfg.get("notify_via"))
        owners = label("", "caption", True)
        col.addWidget(_field("Approvers (agents)", rows))
        col.addWidget(owners)
        col.addWidget(_field("When several approvers", mode))
        col.addWidget(_field("Message to the owner", message))
        col.addWidget(_field("Notify through", via))
        col.addWidget(_field("Wait up to", hours))
        col.addWidget(_field("If nobody answers", on_timeout))

        def refresh():
            ids = [r["agent_id"] for r in rows.get()]
            owners.setText("\n".join(f"{i + 1}. {nc.describe_approver(a)}" for i, a in enumerate(ids)))
        rows.changed.connect(refresh)
        refresh()
        self._watch(rows, mode, message, hours, on_timeout, via)
        self._track(lambda: {"approvers": [r["agent_id"] for r in rows.get()], "mode": mode.currentData(),
                             "message": message.toPlainText(), "timeout_hours": hours.value(),
                             "on_timeout": on_timeout.currentData(), "notify_via": via.currentData()})
        add("Approvers", w)

    def _page_agent(self, node, cfg, add) -> None:
        w, col = _column(10)
        agent = _combo([("Choose an agent…", "")] + [(a["name"], a["id"]) for a in sample.AGENTS], cfg.get("agent_id"))
        from ..services.ai import provider_choices
        ai = _combo([("Choose an AI provider…", "")] + [(n, i) for n, i in provider_choices()],
                    cfg.get("ai_provider_id"))
        owner = label("", "caption", True)
        rules = RowsEditor([("when", "text", "When… e.g. amount over 5,000", None, 3),
                            ("action", "combo", "", nc.AGENT_ACTIONS, 2)], "Add rule",
                           "No rules: the agent follows the workflow as designed.")
        rules.set(cfg.get("rules", []))
        scope = RowsEditor([("name", "combo", "", [(i.name, i.key) for i in CATALOG.values()
                                                    if not i.core], 1)], "Allow an integration",
                           "The agent may use every integration in this workflow.")
        scope.set([{"name": k} for k in cfg.get("scope", [])])
        limit = QLineEdit(cfg.get("approval_over", ""), placeholderText="e.g. 5000  (ask the owner above this amount)")
        log = QCheckBox("Record every action in the owner's activity log")
        log.setChecked(bool(cfg.get("log_activity", True)))
        routines = RoutinesEditor()
        routines.set(cfg.get("routines") or [])
        col.addWidget(_field("Agent", agent))
        col.addWidget(_field("AI provider", ai))
        col.addWidget(owner)
        col.addWidget(label("Routines the agent must understand", "h3"))
        col.addWidget(label("The AI learns these steps. They do not show on the canvas. "
                            "Messaging, Payment and Integration steps become separate nodes "
                            "after this AI box.",
                            "caption", True))
        col.addWidget(routines)
        col.addWidget(_field("Rules for its activity", rules))
        col.addWidget(_field("Allowed integrations", scope))
        col.addWidget(_field("Owner approval above amount", limit))
        col.addWidget(log)

        def refresh():
            a = agent.currentData()
            if not a:
                owner.setText("Each agent is matched to one owner employee and acts for them.")
                return
            emp, boss = nc.owner_of(a), nc.manager_of(a)
            text = f"Owner: {emp.get('name', '?')}, {emp.get('position', '')} ({emp.get('department', '')})"
            owner.setText(text + (f"\nManager for escalation: {boss['name']}" if boss else ""))
            if not routines.get() and emp.get("routines"):
                routines.set(emp.get("routines"))   # copy the employee's routines into this AI box
                node.config["routines"] = routines.get()
                node.sync_size()
                self.changed.emit(node)
        agent.currentIndexChanged.connect(refresh)
        refresh()
        self._watch(agent, ai, routines, rules, scope, limit, log)
        self._track(lambda: {"agent_id": agent.currentData(), "ai_provider_id": ai.currentData() or "",
                             "rules": rules.get(), "routines": routines.get(),
                             "scope": [r["name"] for r in scope.get()], "approval_over": limit.text().strip(),
                             "log_activity": log.isChecked()})
        add("Agent", w)

    def _page_code(self, node, cfg, add) -> None:
        w, col = _column(10)
        lang = _combo(["Python", "JavaScript"], cfg.get("language"))
        src = QPlainTextEdit(cfg.get("source", ""))
        src.setMinimumHeight(240)
        src.setStyleSheet("font-family: Consolas, 'Courier New', monospace;")
        col.addWidget(_field("Language", lang))
        col.addWidget(_field("Code", src))
        self._watch(lang, src)
        self._track(lambda: {"language": lang.currentData(), "source": src.toPlainText()})
        add("Code", w)

    def _page_manual(self, node, cfg, add) -> None:
        w, col = _column(10)
        rows = RowsEditor([("key", "text", "name", None), ("value", "text", "sample value", None)],
                          "Add input field", "Optional: fields a person fills in when starting by hand.")
        rows.set(cfg.get("sample", []))
        col.addWidget(rows)
        self._watch(rows)
        self._track(lambda: {"sample": rows.get()})
        add("Inputs", w)

    # ---- saving
    def _on_edit(self, *_) -> None:
        if not self._loading and self.node is not None:
            self._commit()

    def _commit(self, initial: bool = False) -> None:
        node = self.node
        if node is None:
            return
        if not initial:
            cfg = dict(node.config)
            for getter in self._getters:
                cfg.update(getter())
            node.config = cfg
            name = self.title.text().strip()
            if name:
                node.name = name
            text = nc.summary(node.key, cfg)
            if text:
                node.subtitle = text
            if hasattr(node, "sync_size"):
                node.sync_size()
            node.update()
            self.changed.emit(node)
        issues = nc.problems(node.key, node.config)
        self.problem_label.setStyleSheet(f"color: {theme['err'] if issues else theme['text3']};")
        self.problem_label.setText("\n".join("• " + i for i in issues[:4]) if issues else "All set.")
