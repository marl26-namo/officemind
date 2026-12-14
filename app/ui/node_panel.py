"""Side panel shown when a node is clicked on the canvas.

What it shows depends on the node's profile (see ``services/node_config.py``): integration
connection + endpoints, an HTTP request, schedule, conditions, approvers, agent rules, ...
Every edit is written straight into ``node.config`` and saved with the ``.flow`` file.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QSize, QTime, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QStackedWidget, QTimeEdit, QVBoxLayout, QWidget,
)

from ..automation.integrations import default_registry
from ..automation.nodes.catalog import spec_for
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


def _whole(value, default: int) -> int:
    """A whole number from a node setting, or the default when a word was written there."""
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


_DB_EXAMPLES = {
    "SQLite": "data/officemind.db or sqlite:///data/officemind.db",
    "PostgreSQL": "postgresql://user:password@server:5432/database",
    "MySQL": "mysql://user:password@server:3306/database",
    "Spreadsheet (CSV file)": "data/approvals.csv",
    "Google Sheets": "Pick the saved Google Sheets integration below",
}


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


def _email_choice(value: str = "", people: list[dict] | None = None) -> QComboBox:
    """An editable list of the employee emails, so a person picks instead of typing."""
    box = QComboBox()
    box.setEditable(True)
    box.addItem("Automatic: the agent's employee", "")
    for person in (sample.EMPLOYEES if people is None else people):
        email = str(person.get("email") or "").strip()
        if not email:
            continue
        role = ", ".join(str(person.get(k) or "").strip()
                         for k in ("position", "department") if person.get(k))
        name = str(person.get("name") or "").strip()
        box.addItem(f"{name} — {role} — {email}" if role else f"{name} — {email}", email)
    if value:
        found = box.findData(value)
        box.setCurrentIndex(found if found >= 0 else 0)
        if found < 0:
            box.setCurrentText(str(value))
    else:
        box.setCurrentIndex(0)
    return box


def _email_value(box: QComboBox) -> str:
    """The chosen address, or the text the person typed."""
    index = box.currentIndex()
    if index >= 0 and box.currentText() == box.itemText(index):
        return str(box.itemData(index) or "")
    return box.currentText().strip()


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
        if widget.isEditable():
            widget.editTextChanged.connect(lambda *_: slot())
    elif isinstance(widget, QLineEdit):
        widget.textChanged.connect(lambda *_: slot())
    elif isinstance(widget, QPlainTextEdit):
        widget.textChanged.connect(slot)
    elif isinstance(widget, QSpinBox):
        widget.valueChanged.connect(lambda *_: slot())
    elif isinstance(widget, QCheckBox):
        widget.toggled.connect(lambda *_: slot())


class TimesEditor(QWidget):
    """Times of day picked with a clock, never typed by hand."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._quiet = False
        self._rows: list[tuple[QWidget, QTimeEdit]] = []
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self._holder, self._rows_layout = _column(6)
        col.addWidget(self._holder)
        add = QPushButton("+  Add time")
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(lambda: self.add_time())
        col.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)

    def add_time(self, value: str | None = None) -> None:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        picker = QTimeEdit()
        picker.setDisplayFormat("HH:mm")
        picker.setTime(QTime.fromString(str(value or "08:00"), "HH:mm"))
        picker.timeChanged.connect(lambda *_: self._emit())
        line.addWidget(picker, 1)
        remove = IconButton("x", "", "icon", 14, "Remove")
        remove.setFixedSize(26, 26)
        remove.clicked.connect(lambda: self._remove(row))
        line.addWidget(remove)
        self._rows.append((row, picker))
        self._rows_layout.addWidget(row)
        self._emit()

    def _remove(self, row: QWidget) -> None:
        self._rows = [(r, w) for r, w in self._rows if r is not row]
        row.setParent(None)
        row.deleteLater()
        self._emit()

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    def get(self) -> list[str]:
        return [picker.time().toString("HH:mm") for _row, picker in self._rows]

    def set(self, times: list[str]) -> None:
        self._quiet = True
        for row, _picker in list(self._rows):
            row.setParent(None)
            row.deleteLater()
        self._rows = []
        for time in times or ["08:00"]:
            self.add_time(time)
        self._quiet = False
        self._emit()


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
        self.timeout.setValue(_whole(ep.get("timeout", 30), 30))
        self.retries.setValue(_whole(ep.get("retries", 0), 0))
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
    test_requested = Signal(object)     # run this one step with sample data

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
        self.workspace = None            # the open project, set by the builder

    def _people(self) -> list[dict]:
        """The employees of the open project, for the mail address list."""
        if self.workspace is not None:
            try:
                from ...agents.store import OrgStore
                store = OrgStore(self.workspace.folder("agents") / "agents.db")
                try:
                    return store.list_employees()
                finally:
                    store.close()
            except Exception:            # a missing project must not block the panel
                pass
        return list(sample.EMPLOYEES)

    # ---- lifecycle
    def open_node(self, node) -> None:
        self.node = node
        self._loading = True
        if self._body is not None:
            # The window may already have deleted the old body (a closed panel or a
            # rebuilt page). Never let that stop the next node from opening.
            try:
                self._outer.removeWidget(self._body)
                self._body.deleteLater()
            except RuntimeError:
                pass
            self._body = None
        self._getters = []
        node.config = nc.ensure_config(node.key, node.config, node.subtitle if node.key not in CATALOG
                                       or not CATALOG[node.key].core else "")
        try:
            self._body = self._build(node)
        except Exception:
            self._loading = False       # a half-built page must not block later edits
            self._body = None
            raise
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
        page = getattr(self, f"_page_{profile}", None) or self._page_generic
        page(node, cfg, add)
        if spec_for(node.key) is not None:
            add("About", self._docs_page(spec_for(node.key)))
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

        # Error handling: one policy for every node kind.
        col.addWidget(label("If this step fails", "caption"))
        err_row = QHBoxLayout()
        err_row.setSpacing(6)
        self.on_error = _combo([("Stop the workflow", "stop"),
                                ("Continue with fallback", "continue"),
                                ("Route to the error branch", "branch")],
                               cfg.get("on_error", "stop"))
        self.retries = QSpinBox(minimum=0, maximum=5, suffix=" retry")
        self.retries.setValue(_whole(cfg.get("retries", 0), 0))
        err_row.addWidget(self.on_error, 1)
        err_row.addWidget(self.retries)
        err_holder = QWidget()
        err_holder.setLayout(err_row)
        col.addWidget(err_holder)
        self._watch(self.on_error, self.retries)
        self._track(lambda: {"on_error": self.on_error.currentData(),
                             "retries": self.retries.value()})

        test = QPushButton("Test this step")
        test.setCursor(Qt.CursorShape.PointingHandCursor)
        test.clicked.connect(lambda: self.test_requested.emit(self.node))
        col.addWidget(test)
        self.problem_label = label("", "caption", True)
        col.addWidget(self.problem_label)
        return root

    @staticmethod
    def _kind_text(node, profile: str) -> str:
        it = CATALOG.get(node.key)
        kind = {"trigger": "Trigger", "action": "Action", "logic": "Logic",
                "data": "Data", "ai": "AI",
                "integration": "Integration", "database": "Database", "http": "HTTP request",
                "webhook": "Webhook trigger", "schedule": "Schedule trigger", "if": "Conditions",
                "approval": "Wait for approval", "agent": "Agent rules", "code": "Code",
                "task": "Step in words", "manual": "Manual trigger", "email": "Send email",
                "mailbox": "Read mailbox", "channel_email": "Project mailbox",
                "channel_message": "Project messaging", "word": "Word document",
                "pdf": "PDF document", "excel": "Excel sheet"}.get(profile, profile.replace("_", " ").title())
        return f"{kind}  ·  {it.name}" if it and profile in ("integration", "database") else kind

    def _track(self, getter) -> None:
        self._getters.append(getter)

    def _watch(self, *widgets) -> None:
        for w in widgets:
            if isinstance(w, (RowsEditor, TimesEditor, EndpointEditor, EndpointsEditor, RoutinesEditor)):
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
        code.setValue(_whole(cfg.get("response_code", 200), 200))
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
        every.setValue(_whole(cfg.get("every", 1), 1))
        times = TimesEditor()
        times.set(cfg.get("times", []))
        days_row = QHBoxLayout()
        days = {}
        for d in nc.WEEKDAYS:
            days[d] = QCheckBox(d)
            days[d].setChecked(d in cfg.get("days", []))
            days_row.addWidget(days[d])
        days_w = QWidget()
        days_w.setLayout(days_row)
        dom = QSpinBox(minimum=1, maximum=31)
        dom.setValue(_whole(cfg.get("day_of_month", 1), 1))
        cron = QLineEdit(cfg.get("cron", ""))
        cron.setPlaceholderText("min hour day month weekday")
        tz = QLineEdit(cfg.get("timezone", "Africa/Blantyre"))
        start = QLineEdit(cfg.get("start", ""), placeholderText="YYYY-MM-DD (optional)")
        end = QLineEdit(cfg.get("end", ""), placeholderText="YYYY-MM-DD (optional)")
        skip = QCheckBox("Skip a run if the previous one is still going")
        skip.setChecked(bool(cfg.get("skip_if_running", True)))
        retry = QSpinBox(minimum=0, maximum=10)
        retry.setValue(_whole(cfg.get("retry_failed", 0), 0))
        f_mode, f_every = _field("Repeat", mode), _field("Every (number)", every)
        f_times, f_days = _field("Times of day (pick a time)", times), _field("Weekdays", days_w)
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
                             "times": times.get(),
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
        hours.setValue(_whole(cfg.get("timeout_hours", 24), 24))
        on_timeout = _combo(nc.TIMEOUT_ACTIONS, cfg.get("on_timeout"))
        via = _combo(["In app", "Email", *[i.name for i in CATALOG.values() if i.kind == "Messaging channel"]], cfg.get("notify_via"))
        answer = QLineEdit(cfg.get("answer_url") or "http://127.0.0.1:8765")
        answer.setPlaceholderText("http://127.0.0.1:8765")
        answer_note = label("The Approve and Reject buttons in the email open this address and "
                            "write the answer to the approvals table, so the person need not "
                            "reply. It must reach this computer: use http://127.0.0.1:8765 on "
                            "this PC, or this computer's network address (for example "
                            "http://192.168.1.20:8765) from a phone on the same network. "
                            "Keep OfficeMind open.", "caption", True)
        owners = label("", "caption", True)
        note = label("Email goes through the mailbox in Settings → Channels. \"In app\" also "
                     "sends the email when that mailbox is ready.", "caption", True)
        col.addWidget(_field("Approvers (agents)", rows))
        col.addWidget(note)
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
        self._watch(rows, mode, message, hours, on_timeout, via, answer)
        self._track(lambda: {"approvers": [r["agent_id"] for r in rows.get()], "mode": mode.currentData(),
                             "message": message.toPlainText(), "timeout_hours": hours.value(),
                             "on_timeout": on_timeout.currentData(), "notify_via": via.currentData(),
                             "answer_url": answer.text().strip()})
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

        work, wcol = _column(10)
        instruction = QPlainTextEdit(str(cfg.get("instruction", "")))
        instruction.setPlaceholderText("e.g. Read the inbox, make reports/weekly.docx, then file it "
                                       "in the archive folder")
        instruction.setMinimumHeight(120)
        use_tools = QCheckBox("Let the agent do it with the tools turned on in Connect → Tools")
        use_tools.setChecked(bool(cfg.get("use_tools")))
        save = QLineEdit(str(cfg.get("save_as", "")))
        save.setPlaceholderText("Optional name for the result, e.g. report")
        wcol.addWidget(label("Write the work for this agent. With tools on, it can make and read "
                             "Word, PDF and Excel files, read mail and run commands. A test run "
                             "does not use tools.", "caption", True))
        wcol.addWidget(_field("What the agent does", instruction))
        wcol.addWidget(use_tools)
        wcol.addWidget(_field("Save result as", save))
        self._watch(instruction, use_tools, save)
        self._track(lambda: {"instruction": instruction.toPlainText(),
                             "use_tools": use_tools.isChecked(), "save_as": save.text().strip()})
        add("Work", work)

    def _page_task(self, node, cfg, add) -> None:
        w, col = _column(10)
        col.addWidget(label("A step with no system behind it, for example 'Check the calendar' "
                            "or 'Print the minutes'. The agent does it and the run records it. "
                            "Use {{field}} to insert data from earlier steps.", "caption", True))
        text = QPlainTextEdit(str(cfg.get("instruction", "")))
        text.setPlaceholderText("e.g. Check the calendar and confirm the agenda with the team leaders")
        text.setMinimumHeight(150)
        save = QLineEdit(str(cfg.get("save_as", "")))
        save.setPlaceholderText("Optional name for the result, e.g. brief")
        col.addWidget(_field("What to do", text))
        col.addWidget(_field("Save result as", save))
        self._watch(text, save)
        self._track(lambda: {"instruction": text.toPlainText(), "save_as": save.text().strip()})
        add("Step", w)

    def _page_word(self, node, cfg, add) -> None:
        self._document_page(cfg, add, "word")

    def _page_pdf(self, node, cfg, add) -> None:
        self._document_page(cfg, add, "pdf")

    def _page_excel(self, node, cfg, add) -> None:
        self._document_page(cfg, add, "excel")

    def _document_page(self, cfg, add, kind: str) -> None:
        w, col = _column(10)
        action = _combo(nc.DOCUMENT_ACTIONS[kind], cfg.get("action"))
        path = QLineEdit(str(cfg.get("path", "")))
        path.setPlaceholderText("reports/report.docx" if kind == "word" else
                                "reports/report.pdf" if kind == "pdf" else
                                "reports/sheet.xlsx")
        source = QLineEdit(str(cfg.get("source", "")))
        source.setPlaceholderText("reports/report.docx")
        destination = QLineEdit(str(cfg.get("destination", "")))
        destination.setPlaceholderText("archive/report-{{date}}.docx")
        title = QLineEdit(str(cfg.get("title", "")))
        title.setPlaceholderText("e.g. Weekly report {{date}}")
        paragraphs = QPlainTextEdit(str(cfg.get("paragraphs", "")))
        paragraphs.setPlaceholderText("One line for each paragraph. Use {{field}} for data from earlier steps.")
        paragraphs.setMinimumHeight(110)
        headers = QLineEdit(str(cfg.get("table_headers", "")))
        headers.setPlaceholderText("Optional table: Name, Amount")
        rows = QPlainTextEdit(str(cfg.get("table_rows", "")))
        rows.setPlaceholderText("One row on each line: Power bill, 45000")
        rows.setMinimumHeight(90)
        sheet = QLineEdit(str(cfg.get("sheet", "Sheet1")))
        cells = RowsEditor([("cell", "text", "B4", None), ("value", "text", "new value", None)],
                           "Add cell")
        cells.set(cfg.get("cells", []))
        limit = QSpinBox(minimum=1, maximum=500)
        limit.setValue(_whole(cfg.get("limit", 100), 100))
        find = QLineEdit(str(cfg.get("find", "")))
        find.setPlaceholderText("Text to find")
        replace = QLineEdit(str(cfg.get("replace", "")))
        replace.setPlaceholderText("Text to put there")
        save = QLineEdit(str(cfg.get("save_as", "")))
        save.setPlaceholderText("Optional name for the result, e.g. report")
        f_action = _field("Action", action)
        f_path = _field("File", path, "Inside the project's documents folder.")
        f_source = _field("File to copy", source)
        f_destination = _field("Copy to", destination, "Another folder or name in documents.")
        f_title = _field("Title", title)
        f_paragraphs = _field("Words", paragraphs)
        f_headers = _field("Table columns", headers)
        f_rows = _field("Table rows", rows)
        f_sheet = _field("Sheet name", sheet)
        f_cells = _field("Cells to update", cells)
        f_limit = _field("Most rows to read", limit)
        f_find = _field("Find", find)
        f_replace = _field("Replace with", replace)
        f_save = _field("Save result as", save)
        for widget in (f_action, f_path, f_source, f_destination, f_title, f_paragraphs,
                       f_headers, f_rows, f_sheet, f_cells, f_limit, f_find, f_replace, f_save):
            col.addWidget(widget)

        def show() -> None:
            chosen = action.currentData()
            f_source.setVisible(chosen == "Copy to folder")
            f_destination.setVisible(chosen == "Copy to folder")
            f_path.setVisible(chosen != "Copy to folder")
            f_title.setVisible(chosen in ("Create document", "Create PDF", "Add page"))
            f_paragraphs.setVisible(chosen in ("Create document", "Create PDF", "Add page"))
            f_headers.setVisible(chosen in ("Create document", "Create PDF", "Create sheet"))
            f_rows.setVisible(chosen in ("Create document", "Create PDF", "Create sheet",
                                       "Append rows"))
            f_sheet.setVisible(kind == "excel" and chosen != "Copy to folder")
            f_cells.setVisible(chosen == "Update cells")
            f_limit.setVisible(chosen == "Read rows")
            f_find.setVisible(chosen == "Replace text")
            f_replace.setVisible(chosen == "Replace text")
        action.currentIndexChanged.connect(lambda *_: (show(), self._on_edit()))
        show()
        self._watch(action, path, source, destination, title, paragraphs, headers, rows, sheet,
                    cells, find, replace, limit, save)
        self._track(lambda: {
            "action": action.currentData(), "path": path.text().strip(),
            "source": source.text().strip(), "destination": destination.text().strip(),
            "title": title.text().strip(), "paragraphs": paragraphs.toPlainText(),
            "table_headers": headers.text().strip(), "table_rows": rows.toPlainText(),
            "sheet": sheet.text().strip() or "Sheet1", "cells": cells.get(),
            "limit": limit.value(), "find": find.text(), "replace": replace.text(),
            "save_as": save.text().strip()})
        add("File", w)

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

    def _page_email(self, node, cfg, add) -> None:
        w, col = _column(10)
        col.addWidget(label("Sent from the mailbox in Settings → Channels, so no key is "
                            "needed here. Use {{field}} to insert data from earlier steps.",
                            "caption", True))
        to = _email_choice(str(cfg.get("to", "")), self._people())
        to.setToolTip("Pick an employee. Automatic uses the employee the agent works for.")
        subject = QLineEdit(str(cfg.get("subject", "")))
        subject.setPlaceholderText("e.g. Your leave request {{code}}")
        body = QPlainTextEdit(str(cfg.get("body", "")))
        body.setPlaceholderText("Message text, for example: Hello {{name}}, your request was approved.")
        body.setMinimumHeight(150)
        files = QLineEdit(", ".join(str(p) for p in cfg.get("attachments") or []))
        files.setPlaceholderText("Optional: file names or paths, separated by commas")
        attach = QCheckBox("Attach the documents this run made")
        attach.setChecked(bool(cfg.get("attach_created", True)))
        save = QLineEdit(str(cfg.get("save_as", "")))
        save.setPlaceholderText("Optional name for the result, e.g. mail_result")
        col.addWidget(_field("To", to))
        col.addWidget(_field("Subject", subject))
        col.addWidget(_field("Message", body))
        col.addWidget(_field("Files to attach", files,
                             "A plain name is read from the agent's role folder in documents."))
        col.addWidget(attach)
        col.addWidget(_field("Save result as", save))
        self._watch(to, subject, body, files, attach, save)
        self._track(lambda: {
            "to": _email_value(to), "subject": subject.text().strip(),
            "body": body.toPlainText(),
            "attachments": [p.strip() for p in files.text().split(",") if p.strip()],
            "attach_created": attach.isChecked(),
            "save_as": save.text().strip()})
        add("Email", w)

    def _page_mailbox(self, node, cfg, add) -> None:
        w, col = _column(10)
        col.addWidget(label("Reads the mailbox in Settings → Channels. The messages are kept "
                            "in the run, so a later step can use {{mail}}", "caption", True))
        folder = QLineEdit(str(cfg.get("folder", "INBOX")))
        folder.setPlaceholderText("INBOX")
        unread = QCheckBox("Only unread mail")
        unread.setChecked(bool(cfg.get("unread_only", True)))
        mark = QCheckBox("Mark them as read")
        mark.setChecked(bool(cfg.get("mark_read", True)))
        limit = QSpinBox(minimum=1, maximum=200)
        limit.setValue(_whole(cfg.get("limit", 10), 10))
        save = QLineEdit(str(cfg.get("save_as", "mail")))
        save.setPlaceholderText("mail")
        col.addWidget(_field("Folder", folder))
        col.addWidget(_field("How many to read", limit))
        col.addWidget(unread)
        col.addWidget(mark)
        col.addWidget(_field("Save the messages as", save))
        self._watch(folder, unread, mark, limit, save)
        self._track(lambda: {
            "folder": folder.text().strip() or "INBOX", "unread_only": unread.isChecked(),
            "mark_read": mark.isChecked(), "limit": limit.value(),
            "save_as": save.text().strip() or "mail"})
        add("Mailbox", w)

    def _page_channel_email(self, node, cfg, add) -> None:
        w, col = _column(10)
        col.addWidget(label("Uses the mailbox from Settings → Channels. No key is needed here.",
                            "caption", True))
        action = _combo(["Send email", "Read mailbox"], cfg.get("action", "Send email"))
        col.addWidget(_field("This step", action))
        to = _email_choice(str(cfg.get("to", "")), self._people())
        to.setToolTip("Pick an employee. Automatic uses the employee the agent works for.")
        subject = QLineEdit(str(cfg.get("subject", "")))
        subject.setPlaceholderText("e.g. Your leave request {{code}}")
        body = QPlainTextEdit(str(cfg.get("body", "")))
        body.setMinimumHeight(130)
        files = QLineEdit(", ".join(str(p) for p in cfg.get("attachments") or []))
        attach = QCheckBox("Attach the documents this run made")
        attach.setChecked(bool(cfg.get("attach_created", True)))
        folder = QLineEdit(str(cfg.get("folder", "INBOX")))
        unread = QCheckBox("Only unread mail")
        unread.setChecked(bool(cfg.get("unread_only", True)))
        mark = QCheckBox("Mark them as read")
        mark.setChecked(bool(cfg.get("mark_read", True)))
        limit = QSpinBox(minimum=1, maximum=200)
        limit.setValue(_whole(cfg.get("limit", 10), 10))
        save = QLineEdit(str(cfg.get("save_as", "")))
        col.addWidget(_field("To", to))
        col.addWidget(_field("Subject", subject))
        col.addWidget(_field("Message", body))
        col.addWidget(_field("Files to attach", files))
        col.addWidget(attach)
        col.addWidget(_field("Read folder", folder))
        col.addWidget(_field("How many to read", limit))
        col.addWidget(unread)
        col.addWidget(mark)
        col.addWidget(_field("Save result as", save))
        self._watch(action, to, subject, body, files, attach, folder, unread, mark, limit, save)
        self._track(lambda: {
            "action": action.currentData(), "to": _email_value(to),
            "subject": subject.text().strip(), "body": body.toPlainText(),
            "attachments": [p.strip() for p in files.text().split(",") if p.strip()],
            "attach_created": attach.isChecked(),
            "folder": folder.text().strip() or "INBOX", "unread_only": unread.isChecked(),
            "mark_read": mark.isChecked(), "limit": limit.value(),
            "save_as": save.text().strip()})
        add("Mailbox", w)

    def _page_channel_message(self, node, cfg, add) -> None:
        w, col = _column(10)
        col.addWidget(label("Sends through the WhatsApp or messaging channel in Settings → "
                            "Channels. No key is needed here.", "caption", True))
        to = QLineEdit(str(cfg.get("to", "")))
        to.setPlaceholderText("Phone number, for example 265888123456")
        message = QPlainTextEdit(str(cfg.get("message", "")))
        message.setMinimumHeight(140)
        save = QLineEdit(str(cfg.get("save_as", "")))
        col.addWidget(_field("To", to))
        col.addWidget(_field("Message", message))
        col.addWidget(_field("Save result as", save))
        self._watch(to, message, save)
        self._track(lambda: {"to": to.text().strip(), "message": message.toPlainText(),
                             "save_as": save.text().strip()})
        add("Message", w)

    def _page_data(self, node, cfg, add) -> None:
        w, col = _column(10)
        url = QLineEdit(str(cfg.get("api_url") or ""))
        url.setPlaceholderText("https://your-app.vercel.app")
        saved = (self.workspace.read_json("settings/approval_online.json", {})
                 if self.workspace is not None else {}) or {}
        key = QLineEdit(str(saved.get("api_key") or ""))
        key.setEchoMode(QLineEdit.Password)
        col.addWidget(_field("API address", url))
        col.addWidget(_field("API key", key, "The same value as API_KEY in Vercel."))
        self._watch(url, key)

        def values() -> dict:
            if self.workspace is not None and (key.text().strip() or url.text().strip()):
                self.workspace.write_json("settings/approval_online.json",
                                          {"api_key": key.text().strip(),
                                           "url": url.text().strip().rstrip("/")})
            return {"api_url": url.text().strip()}
        self._track(values)
        add("Approval API", w)

    def _page_manual(self, node, cfg, add) -> None:
        w, col = _column(10)
        rows = RowsEditor([("key", "text", "name", None), ("value", "text", "sample value", None)],
                          "Add input field", "Optional: fields a person fills in when starting by hand.")
        rows.set(cfg.get("sample", []))
        col.addWidget(rows)
        self._watch(rows)
        self._track(lambda: {"sample": rows.get()})
        add("Inputs", w)

    def _page_integration_action(self, node, cfg, add) -> None:
        """Connection, action and inputs of a Phase 3 integration node."""
        integration = default_registry().get(node.key)
        if integration is None:
            w, col = _column(8)
            col.addWidget(label(f"'{node.key}' is not an installed integration.", "muted", True))
            add("About", w)
            return
        w, col = _column(10)
        conn_type = integration.connection_type
        col.addWidget(label(f"Needs a {conn_type} connection. The key stays in the "
                            f"connection, not in this workflow.", "caption", True))
        pick = QComboBox()
        new_btn, edit_btn = QPushButton("New"), QPushButton("Edit")
        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(pick, 1)
        line.addWidget(new_btn)
        line.addWidget(edit_btn)
        conn_holder = QWidget()
        conn_holder.setLayout(line)

        def fill(select: str = "") -> None:
            pick.blockSignals(True)
            pick.clear()
            pick.addItem("Choose a connection…", "")
            records = self.connections.list(conn_type) if self.connections is not None else []
            for record in records:
                pick.addItem(record.get("name", "Connection"), record.get("id", ""))
            pick.setCurrentIndex(max(0, pick.findData(select or cfg.get("connection_id", ""))))
            pick.blockSignals(False)
            edit_btn.setEnabled(bool(pick.currentData()))

        def open_connection(existing=None) -> None:
            if self.connections is None:
                return
            dialog = ConnectionDialog(self.connections, conn_type, self, existing, integration.name)
            if dialog.exec():
                fill("" if dialog.deleted else dialog.saved["id"])
                self._on_edit()

        pick.currentIndexChanged.connect(
            lambda *_: (edit_btn.setEnabled(bool(pick.currentData())), self._on_edit()))
        new_btn.clicked.connect(lambda: open_connection())
        edit_btn.clicked.connect(
            lambda: open_connection(self.connections.get(pick.currentData())))
        fill()
        col.addWidget(_field("Connection", conn_holder))

        actions = integration.actions()
        action = _combo([(a.name, a.key) for a in actions],
                        cfg.get("action") or (actions[0].key if actions else ""))
        col.addWidget(_field("Action", action))
        holder, holder_col = _column(8)
        col.addWidget(holder)
        widgets: dict = {}
        saved = dict(cfg.get("inputs") or {})

        def clear_layout(layout) -> None:
            while layout.count():
                item = layout.takeAt(0)
                child = item.widget()
                if child is not None:
                    child.deleteLater()

        def build_inputs() -> None:
            clear_layout(holder_col)
            widgets.clear()
            spec = integration.action(action.currentData() or "")
            if spec is None or not spec.inputs:
                holder_col.addWidget(label("This action needs no settings.", "caption", True))
                return
            for field in spec.inputs:
                value = saved.get(field.key, field.default)
                if field.kind == "textarea":
                    widget = QPlainTextEdit(str(value or ""))
                    widget.setMinimumHeight(90)
                elif field.kind == "json":
                    widget = QPlainTextEdit(str(value or ""))
                    widget.setMinimumHeight(80)
                elif field.kind == "number":
                    widget = QSpinBox(minimum=-1_000_000, maximum=1_000_000)
                    widget.setValue(_whole(value, 0))
                elif field.kind == "boolean":
                    widget = QCheckBox(field.label)
                    widget.setChecked(bool(value))
                elif field.kind == "select":
                    widget = _combo(list(field.options), value)
                else:
                    widget = QLineEdit(str(value or ""))
                    widget.setPlaceholderText(field.help)
                _wire(widget, self._on_edit)
                widgets[field.key] = widget
                holder_col.addWidget(widget if isinstance(widget, QCheckBox)
                                     else _field(field.label, widget, field.help))

        def values() -> dict:
            spec = integration.action(action.currentData() or "")
            inputs = {}
            for field in (spec.inputs if spec else ()):
                widget = widgets.get(field.key)
                if widget is None:
                    continue
                if isinstance(widget, QCheckBox):
                    inputs[field.key] = widget.isChecked()
                elif isinstance(widget, QSpinBox):
                    inputs[field.key] = widget.value()
                elif isinstance(widget, QComboBox):
                    inputs[field.key] = widget.currentData()
                elif isinstance(widget, QPlainTextEdit):
                    inputs[field.key] = widget.toPlainText()
                else:
                    inputs[field.key] = widget.text().strip()
            return {"connection_id": pick.currentData() or "",
                    "action": action.currentData() or "", "inputs": inputs}

        def action_changed() -> None:
            build_inputs()
            self._on_edit()

        action.currentIndexChanged.connect(lambda *_: action_changed())
        build_inputs()
        self._track(values)
        add("Action", w)

        about, about_col = _column(8)
        about_col.addWidget(label(integration.description, "muted", True))
        spec = integration.action(cfg.get("action") or "")
        if spec is not None and spec.description:
            about_col.addWidget(label(spec.description, "caption", True))
        about_col.addWidget(_field("Output", label(spec.save_as if spec else "result", "muted")))
        add("About", about)

    def _page_generic(self, node, cfg, add) -> None:
        """Build the form of a Phase 2 node from its catalog record."""
        spec = spec_for(node.key)
        w, col = _column(10)
        getters: list[tuple[str, object]] = []
        for item in (spec.fields if spec else ()):
            value = cfg.get(item.name, item.default)
            if item.kind == "rows":
                ed = RowsEditor([tuple(c) for c in item.columns], item.label or "Add row", item.help)
                ed.set(list(value or []))
                self._watch(ed)
                getters.append((item.name, ed.get))
                col.addWidget(_field(item.label, ed, item.help))
            elif item.kind == "select":
                box = _combo(list(item.options), value)
                self._watch(box)
                getters.append((item.name, box.currentData))
                col.addWidget(_field(item.label, box, item.help))
            elif item.kind == "textarea":
                ed = QPlainTextEdit(str(value or ""))
                ed.setMinimumHeight(110)
                self._watch(ed)
                getters.append((item.name, ed.toPlainText))
                col.addWidget(_field(item.label, ed, item.help))
            elif item.kind == "number":
                spin = QSpinBox(minimum=-1_000_000, maximum=1_000_000)
                spin.setValue(_whole(value, 0))
                self._watch(spin)
                getters.append((item.name, spin.value))
                col.addWidget(_field(item.label, spin, item.help))
            elif item.kind == "boolean":
                check = QCheckBox(item.label)
                check.setChecked(bool(value))
                self._watch(check)
                getters.append((item.name, check.isChecked))
                col.addWidget(check)
                if item.help:
                    col.addWidget(label(item.help, "caption", True))
            else:
                ed = QLineEdit(str(value or ""))
                self._watch(ed)
                getters.append((item.name, lambda e=ed: e.text().strip()))
                col.addWidget(_field(item.label, ed, item.help))
        self._track(lambda: {name: get() for name, get in getters})
        add("Settings", w)

    @staticmethod
    def _docs_page(spec) -> QWidget:
        """How this node works, what it reads and what it writes."""
        w, col = _column(8)
        text = label(spec.docs or spec.description, "caption", True)
        text.setWordWrap(True)
        col.addWidget(text)
        col.addWidget(_field("Input", label(", ".join(spec.inputs), "muted")))
        col.addWidget(_field("Output", label(", ".join(spec.outputs), "muted")))
        if spec.fields:
            names = ", ".join(f.label for f in spec.fields)
            col.addWidget(_field("Settings", label(names, "caption", True)))
        return w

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
