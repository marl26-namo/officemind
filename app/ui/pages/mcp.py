"""MCP Servers: connect AI clients to the bundled Office servers.

Tabs: AI client config (edit/overwrite the JSON of installed AI apps),
Servers (setup status of Word, and the planned Excel/PowerPoint/Outlook),
Permissions (policy + approval inbox) and Activity (audit log).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, QStandardPaths, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QBoxLayout, QComboBox, QDialog, QFileDialog,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QSizePolicy, QStackedWidget,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from mcp_servers.common import gate
from ...services.mcp import config_io
from ...services.mcp.clients import CustomPathStore, DetectedClient, detect_clients
from ...services.mcp.health import Health, check_server
from ...services.mcp.registry import SERVERS, ServerSpec, app_installed, server_entry
from ..icons import node_pixmap
from ..theme import theme
from ..responsive import FlowLayout, PageMargins
from ..widgets import (
    Badge, Card, Chips, EmptyState, IconButton, PageHeader, Toggle, divider, label,
    scrolled,
)

TABS = ["AI client config", "Servers", "Permissions", "Activity"]
MODE_LABELS = {"allow": "Allow", "ask": "Ask me", "deny": "Block"}
CATEGORY_TEXT = {
    "read": ("Read", "Open and read documents, comments and tracked changes"),
    "write": ("Edit", "Create, edit, format, add tables and comments, save"),
    "destructive": ("Destructive", "Delete, replace, accept/reject changes, protect, convert"),
}
CATEGORY_TONE = {"read": "ok", "write": "warn", "destructive": "err"}


def default_home() -> Path:
    override = os.environ.get("OFFICEMIND_MCP_HOME")
    if override:
        return Path(override)
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / "mcp"


class HealthWorker(QThread):
    done = Signal(str, object)

    def __init__(self, spec: ServerSpec):
        super().__init__()
        self.spec = spec

    def run(self):
        self.done.emit(self.spec.id, check_server(self.spec))


# ------------------------------------------------------------------ tab 1
class AppRowDelegate(QStyledItemDelegate):
    """Two-line row for the installed-apps list: name on top, file status below.

    Painting the text ourselves lets long names elide instead of forcing the
    list (and the whole page) wider, which is what caused the stray scrollbar.
    """

    ROW_HEIGHT = 50

    def sizeHint(self, option, index) -> QSize:
        return QSize(0, theme.px(self.ROW_HEIGHT, 44))

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name = opt.text
        opt.text, opt.icon = "", QIcon()
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        found = bool(index.data(Qt.ItemDataRole.UserRole))
        status = "Config file found" if found else "No config file yet"
        rect = opt.rect.adjusted(12, 0, -12, 0)
        name_font, status_font = QFont(opt.font), QFont(opt.font)
        name_font.setPixelSize(theme.px(13))
        name_font.setWeight(QFont.Weight.DemiBold)
        status_font.setPixelSize(theme.px(11))
        gap = 2
        name_h = QFontMetrics(name_font).height()
        status_h = QFontMetrics(status_font).height()
        top = rect.top() + (rect.height() - (name_h + gap + status_h)) // 2

        painter.save()
        painter.setFont(name_font)
        painter.setPen(theme.color("text"))
        painter.drawText(rect.left(), top, rect.width(), name_h,
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         QFontMetrics(name_font).elidedText(
                             name, Qt.TextElideMode.ElideRight, rect.width()))
        painter.setFont(status_font)
        painter.setPen(theme.color("ok" if found else "text3"))
        painter.drawText(rect.left(), top + name_h + gap, rect.width(), status_h,
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         status)
        painter.restore()


class ConfigTab(QWidget):
    SIDE_WIDTH = 260       # width of the apps column when it sits beside the editor
    GAP = 16
    STACK_AT = 840         # below this tab width the apps list moves above the editor
    FOOTER_STACK_AT = 600  # below this editor width the status text sits above Save
    MAX = 16777215         # QWIDGETSIZE_MAX

    def __init__(self, home: Path):
        super().__init__()
        self.home = home
        self.backups = home / "backups"
        self.store = CustomPathStore(home / "custom_client_paths.json")
        self.clients: list[DetectedClient] = []
        self.current: DetectedClient | None = None
        self._loading = False
        self._stacked: bool | None = None
        self._footer_stacked: bool | None = None

        self.root = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(self.GAP)

        # ---- left: installed apps
        self.side = Card(14, 10)
        self.side.setFixedWidth(self.SIDE_WIDTH)
        self.side.body.addWidget(label("Installed AI apps", "h2"))
        self.side.body.addWidget(label("Only apps found on this PC are listed.", "caption", True))
        self.list = QListWidget()
        self.list.setItemDelegate(AppRowDelegate(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setUniformItemSizes(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.list.currentRowChanged.connect(self._on_select)
        self.side.body.addWidget(self.list, 1)
        self.side.body.addWidget(divider())
        actions = QHBoxLayout()
        actions.setSpacing(6)
        add = IconButton("plus", "Add config path…", "", 14)
        add.clicked.connect(self._add_path)
        actions.addWidget(add, 1)
        refresh = IconButton("refresh", "", "", 14, "Rescan this PC for AI apps")
        refresh.setAccessibleName("Rescan")
        refresh.setFixedWidth(44)
        refresh.clicked.connect(lambda: self.reload_clients())
        actions.addWidget(refresh)
        self.side.body.addLayout(actions)
        self.root.addWidget(self.side)

        # ---- right: editor
        self.editor_card = Card(18, 10)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.title = label("", "h2")
        top.addWidget(self.title)
        self.file_badge = Badge("", "neutral")
        top.addWidget(self.file_badge)
        top.addStretch()
        self.remove_btn = IconButton("x", "Remove path", "ghost", 14)
        self.remove_btn.clicked.connect(self._remove_path)
        top.addWidget(self.remove_btn)
        self.editor_card.body.addLayout(top)
        # Read-only line edit: selectable like a label, but never forces the card wider.
        self.path_label = QLineEdit()
        self.path_label.setObjectName("PathField")
        self.path_label.setReadOnly(True)
        self.path_label.setTextMargins(-2, 0, 0, 0)   # line up with the title above
        self.editor_card.body.addWidget(self.path_label)
        self.note_label = label("", "caption", True)
        self.editor_card.body.addWidget(self.note_label)

        # editor tools wrap onto a second row instead of widening the page
        tools = FlowLayout(spacing=8, row_spacing=8)
        self.add_word = IconButton("plus", "Add Word server", "", 14)
        self.add_word.setToolTip("Insert the OfficeMind Word MCP entry into the JSON below")
        self.add_word.clicked.connect(self._insert_word)
        tools.addWidget(self.add_word)
        self.format_btn = IconButton("code", "Format", "", 14)
        self.format_btn.clicked.connect(self._format)
        tools.addWidget(self.format_btn)
        self.reload_btn = IconButton("refresh", "Reload from file", "", 14)
        self.reload_btn.clicked.connect(lambda: self._load_current(confirm=True))
        tools.addWidget(self.reload_btn)
        self.restore_btn = IconButton("clock", "Restore backup", "", 14)
        self.restore_btn.clicked.connect(self._restore_menu)
        tools.addWidget(self.restore_btn)
        self.editor_card.body.addLayout(tools)

        self.editor = QPlainTextEdit()
        font = QFont("Cascadia Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPixelSize(theme.px(12))
        self.editor.setFont(font)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setMinimumHeight(180)
        self.editor.setPlaceholderText("Paste the MCP JSON here, then press Save to AI app.")
        self.editor.textChanged.connect(self._validate)
        self.editor_card.body.addWidget(self.editor, 1)

        # footer: validation status on the left, how and where to save on the right
        self.editor_card.body.addWidget(divider())
        self.status = label("", "caption", True)
        self.mode = QComboBox()
        self.mode.addItem("Overwrite whole file", "overwrite")
        self.mode.addItem("Merge servers only", "merge")
        self.mode.setToolTip("Overwrite replaces the file with exactly this JSON. "
                             "Merge keeps the app's other settings and only adds these servers.")
        self.save_btn = IconButton("tick", "Save to AI app", "primary", 14)
        self.save_btn.clicked.connect(self._save)
        self.footer = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.footer.setSpacing(12)
        self.footer.addWidget(self.status, 1)
        self.footer.setAlignment(self.status, Qt.AlignmentFlag.AlignVCenter)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self.mode)
        controls.addWidget(self.save_btn)
        self.footer.addLayout(controls)
        self.footer.setAlignment(controls, Qt.AlignmentFlag.AlignRight)
        self.editor_card.body.addLayout(self.footer)

        self.empty = EmptyState("plug", "No AI app found",
                                "Install Claude Desktop, Cursor, Windsurf or similar, or add the "
                                "path of its MCP config file.")
        self.root.addWidget(self.editor_card, 1)
        self.root.addWidget(self.empty, 1)
        self.reload_clients()

    # ---- responsive layout
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_layout()

    def _apply_layout(self, force: bool = False):
        """Side-by-side when there is room, apps list above the editor when there is not."""
        stacked = self.width() < self.STACK_AT
        if force or stacked != self._stacked:
            self._stacked = stacked
            if stacked:
                self.root.setDirection(QBoxLayout.Direction.TopToBottom)
                self.side.setMinimumWidth(0)
                self.side.setMaximumWidth(self.MAX)
            else:
                self.root.setDirection(QBoxLayout.Direction.LeftToRight)
                self.side.setFixedWidth(self.SIDE_WIDTH)
                self.list.setMinimumHeight(0)
                self.list.setMaximumHeight(self.MAX)
            self.root.setStretchFactor(self.side, 0)
        if self._stacked:
            # show at most three apps before the list scrolls, so the editor keeps the room
            row = theme.px(AppRowDelegate.ROW_HEIGHT, 44)
            height = max(1, min(len(self.clients), 3)) * row + 8
            self.list.setMinimumHeight(height)
            self.list.setMaximumHeight(height)
        editor_width = self.width() if self._stacked else self.width() - self.SIDE_WIDTH - self.GAP
        footer_stacked = editor_width < self.FOOTER_STACK_AT
        if force or footer_stacked != self._footer_stacked:
            self._footer_stacked = footer_stacked
            self.footer.setDirection(QBoxLayout.Direction.TopToBottom if footer_stacked
                                     else QBoxLayout.Direction.LeftToRight)

    # ---- clients
    def reload_clients(self, select_id: str | None = None):
        self.clients = detect_clients(self.store.load())
        self.list.blockSignals(True)
        self.list.clear()
        for client in self.clients:
            item = QListWidgetItem(client.name)
            item.setData(Qt.ItemDataRole.UserRole, client.exists)
            item.setToolTip(str(client.path))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._apply_layout(force=True)
        has = bool(self.clients)
        self.editor_card.setVisible(has)
        self.empty.setVisible(not has)
        self.current = None
        if has:
            row = next((i for i, c in enumerate(self.clients) if c.id == select_id), 0)
            self.list.setCurrentRow(row)  # normally emits currentRowChanged -> loads the file
            if self.current is None:
                self._on_select(row)

    def _on_select(self, row: int):
        if row < 0 or row >= len(self.clients):
            return
        if self.current and self._dirty() and self.clients[row].id != self.current.id:
            answer = QMessageBox.question(
                self, "Unsaved changes",
                f"Discard the unsaved edits for {self.current.name}?")
            if answer != QMessageBox.StandardButton.Yes:
                self.list.blockSignals(True)
                self.list.setCurrentRow(next(i for i, c in enumerate(self.clients)
                                             if c.id == self.current.id))
                self.list.blockSignals(False)
                return
        self.current = self.clients[row]
        self._load_current()

    def _dirty(self) -> bool:
        return self.editor.document().isModified()

    def _load_current(self, confirm: bool = False):
        client = self.current
        if not client:
            return
        if confirm and self._dirty():
            if QMessageBox.question(self, "Reload", "Discard your edits and reload the file?") \
                    != QMessageBox.StandardButton.Yes:
                return
        try:
            text = config_io.read_config(client.path)
        except config_io.ConfigError as exc:
            text = ""
            self._set_status(str(exc), "error")
        try:  # show it tidy when it is valid, untouched when it is not
            text = config_io.pretty(config_io.parse_config(text)) if text.strip() else text
        except config_io.ConfigError:
            pass
        self._loading = True
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self._loading = False
        exists = client.path.is_file()
        self.title.setText(client.name)
        self.file_badge.set_tone("ok" if exists else "warn",
                                 "Config file found" if exists else "Will be created on save")
        self.path_label.setText(str(client.path))
        self.path_label.setCursorPosition(0)
        self.path_label.setToolTip(str(client.path))
        self.note_label.setText(client.note)
        self.note_label.setVisible(bool(client.note))
        self.remove_btn.setVisible(client.custom)
        self.restore_btn.setEnabled(bool(config_io.list_backups(self.backups, client.id)))
        self._validate()

    # ---- editor
    def _set_status(self, text: str, role: str = "caption"):
        self.status.setText(text)
        self.status.setProperty("role", role)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _validate(self):
        if self._loading or not self.current:
            return
        text = self.editor.toPlainText()
        if not text.strip():
            self._set_status("Empty. Paste JSON to continue.")
            self.save_btn.setEnabled(False)
            return
        try:
            config_io.parse_config(text)
        except config_io.ConfigError as exc:
            self._set_status(str(exc), "error")
            self.save_btn.setEnabled(False)
            return
        self.save_btn.setEnabled(True)
        self._set_status("Valid JSON.")

    def _format(self):
        try:
            text = config_io.pretty(config_io.parse_config(self.editor.toPlainText()))
        except config_io.ConfigError as exc:
            self._set_status(str(exc), "error")
            return
        self.editor.setPlainText(text)

    def _insert_word(self):
        if not self.current:
            return
        spec = next(s for s in SERVERS if s.id == "word")
        try:
            text = config_io.insert_server(self.editor.toPlainText(), self.current.servers_key,
                                           spec.entry_name, server_entry(spec, self.home))
        except config_io.ConfigError as exc:
            self._set_status(f"Fix the JSON first. {exc}", "error")
            return
        self.editor.setPlainText(text)

    def _save(self):
        client = self.current
        if not client:
            return
        text = self.editor.toPlainText()
        mode = self.mode.currentData()
        try:
            config_io.parse_config(text)
            dropped = config_io.preview_dropped_keys(client.path, text) if mode == "overwrite" else []
        except config_io.ConfigError as exc:
            self._set_status(str(exc), "error")
            return
        lines = [f"{'Overwrite' if mode == 'overwrite' else 'Merge servers into'} the "
                 f"{client.name} config?", "", str(client.path)]
        if client.path.is_file():
            lines += ["", "A backup of the current file is saved first, so you can restore it."]
        if dropped:
            lines += ["", "These existing top-level settings are not in your JSON and will be "
                          "removed: " + ", ".join(dropped)
                      + "\n(Choose \"Merge servers only\" to keep them.)"]
        if QMessageBox.question(self, "Save to AI app", "\n".join(lines)) \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            if mode == "overwrite":
                result = config_io.overwrite_config(client.path, text, self.backups, client.id)
            else:
                result = config_io.merge_servers(client.path, text, client.servers_key,
                                                 self.backups, client.id)
        except config_io.ConfigError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return
        self._load_current()
        self._set_status(f"Saved. Restart {client.name} to load the new servers."
                         + (f" Backup: {result.backup.name}" if result.backup else ""))

    def _restore_menu(self):
        client = self.current
        if not client:
            return
        menu = QMenu(self)
        for backup in config_io.list_backups(self.backups, client.id)[:10]:
            menu.addAction(backup.name, lambda b=backup: self._restore(b))
        menu.exec(self.restore_btn.mapToGlobal(self.restore_btn.rect().bottomLeft()))

    def _restore(self, backup: Path):
        client = self.current
        if not client or QMessageBox.question(
                self, "Restore backup", f"Replace {client.path.name} with {backup.name}?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            config_io.restore_backup(backup, client.path, self.backups, client.id)
        except (config_io.ConfigError, OSError) as exc:
            QMessageBox.warning(self, "Could not restore", str(exc))
            return
        self._load_current()
        self._set_status(f"Restored {backup.name}.")

    # ---- custom paths
    def _add_path(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Choose the MCP config JSON file", str(Path.home()),
            "JSON (*.json);;All files (*)", "", QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.store.add(path)
            self.reload_clients(select_id=f"custom:{Path(path).expanduser()}")

    def _remove_path(self):
        if self.current and self.current.custom:
            self.store.remove(str(self.current.path))
            self.reload_clients()


# ------------------------------------------------------------------ tab 2
class ServerCard(Card):
    def __init__(self, spec: ServerSpec, home: Path):
        super().__init__(18, 10)
        self.spec, self.home = spec, home
        self.health: Health | None = None
        self._worker: HealthWorker | None = None
        top = QHBoxLayout()
        top.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(node_pixmap(spec.icon_key, 40))
        icon.setFixedSize(40, 40)
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(label(spec.title, "h2"))
        col.addWidget(label(spec.summary, "muted", True))
        top.addLayout(col, 1)
        top.addWidget(Badge("Available" if spec.implemented else "Planned",
                            "ok" if spec.implemented else "neutral"), 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)
        if not spec.implemented:
            self.body.addWidget(label(
                "Uses the same permission and approval system as Word once it ships.", "caption", True))
            return
        self.app_badge = Badge("", "neutral")
        self.dep_badge = Badge("Not checked", "neutral")
        row = FlowLayout(spacing=8, row_spacing=6)
        row.addWidget(self.app_badge)
        row.addWidget(self.dep_badge)
        self.body.addLayout(row)
        self.detail = label("", "caption", True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # a long interpreter path must wrap or clip, never widen the card
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail.setVisible(False)      # shown once a check has something to report
        self.body.addWidget(self.detail)
        buttons = FlowLayout(spacing=6, row_spacing=4)
        self.check_btn = IconButton("refresh", "Check setup", "", 14)
        self.check_btn.clicked.connect(self.run_check)
        buttons.addWidget(self.check_btn)
        copy_json = IconButton("code", "Copy launch JSON", "", 14)
        copy_json.clicked.connect(self._copy_json)
        buttons.addWidget(copy_json)
        self.copy_install = IconButton("download", "Copy install command", "", 14)
        self.copy_install.clicked.connect(self._copy_install)
        self.copy_install.setEnabled(False)
        buttons.addWidget(self.copy_install)
        self.body.addLayout(buttons)
        self.update_app_badge()

    def update_app_badge(self):
        ok = app_installed(self.spec)
        self.app_badge.set_tone("ok" if ok else "warn",
                                f"{self.spec.app} detected" if ok else
                                f"{self.spec.app} not detected (live editing needs Windows + Office)")

    def run_check(self):
        self.check_btn.set_loading(True)
        self.update_app_badge()
        self._worker = HealthWorker(self.spec)
        self._worker.done.connect(self._on_health)
        self._worker.start()

    def _on_health(self, _id: str, health: Health):
        self.check_btn.set_loading(False)
        self.health = health
        self.detail.setVisible(True)
        if not health.python_ok:
            self.dep_badge.set_tone("err", "Python problem")
            self.detail.setText(health.error)
        elif health.missing:
            self.dep_badge.set_tone("warn", "Missing: " + ", ".join(health.missing))
            self.detail.setText(f"Python: {health.python}")
        else:
            self.dep_badge.set_tone("ok", "Ready")
            self.detail.setText(f"Python: {health.python}")
        self.copy_install.setEnabled(health.python_ok and bool(health.missing))

    def _copy_json(self):
        entry = {"mcpServers": {self.spec.entry_name: server_entry(self.spec, self.home)}}
        QGuiApplication.clipboard().setText(json.dumps(entry, indent=2))

    def _copy_install(self):
        if self.health:
            QGuiApplication.clipboard().setText(self.health.install_command(self.spec))


class ServersTab(QWidget):
    def __init__(self, home: Path):
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        self.cards = [ServerCard(spec, home) for spec in SERVERS]
        for card in self.cards:
            col.addWidget(card)
        col.addStretch()


# ------------------------------------------------------------------ approval dialog
class ApprovalDialog(QDialog):
    decided = Signal(str, str)  # request id, decision

    def __init__(self, request: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.request = request
        self.setWindowTitle("Approval needed")
        self.setModal(False)
        self.setMinimumWidth(460)
        col = QVBoxLayout(self)
        col.setContentsMargins(22, 20, 22, 18)
        col.setSpacing(10)
        col.addWidget(label(f"An AI agent wants to use {request.get('app', 'an app')}", "h2", True))
        row = QHBoxLayout()
        row.addWidget(label(request.get("tool", ""), "h3"))
        category = request.get("category", "write")
        row.addWidget(Badge(CATEGORY_TEXT.get(category, (category,))[0], CATEGORY_TONE.get(category, "warn")))
        row.addStretch()
        col.addLayout(row)
        for key, value in (request.get("args") or {}).items():
            col.addWidget(label(f"{key}: {value}", "caption", True))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for text, variant, decision in (("Approve", "success", "approve"),
                                        ("Approve for this session", "ghost", "approve_session"),
                                        ("Deny", "danger", "deny")):
            button = IconButton("", text, variant)
            button.clicked.connect(lambda _=False, d=decision: self._choose(d))
            buttons.addWidget(button)
        col.addLayout(buttons)

    def _choose(self, decision: str):
        self.decided.emit(self.request["id"], decision)
        self.accept()


# ------------------------------------------------------------------ tab 3
class PermissionsTab(QWidget):
    changed = Signal()

    def __init__(self, home: Path, settings: QSettings):
        super().__init__()
        self.home, self.settings = home, settings
        self._rows: dict[str, dict] = {}
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        self.pending_card = Card(18, 10)
        head = QHBoxLayout()
        head.addWidget(label("Waiting for approval", "h2"))
        head.addStretch()
        head.addWidget(label("Pop up automatically", "caption"))
        self.auto_toggle = Toggle(settings.value("mcp/autoPrompt", True, type=bool))
        self.auto_toggle.toggled.connect(lambda v: settings.setValue("mcp/autoPrompt", v))
        head.addWidget(self.auto_toggle)
        self.pending_card.body.addLayout(head)
        self.pending_list = QVBoxLayout()
        self.pending_list.setSpacing(8)
        self.pending_card.body.addLayout(self.pending_list)
        self.pending_empty = label("Nothing waiting. Requests appear here while an AI agent is blocked.",
                                   "caption", True)
        self.pending_card.body.addWidget(self.pending_empty)
        col.addWidget(self.pending_card)

        policy = gate.load_policy(home)
        for spec in (s for s in SERVERS if s.implemented):
            col.addWidget(self._server_card(spec, gate.server_policy(policy, spec.id)))
        col.addStretch()

    def _server_card(self, spec: ServerSpec, sp: dict) -> Card:
        card = Card(18, 10)
        head = QHBoxLayout()
        head.addWidget(label(f"{spec.app} permissions", "h2"))
        head.addStretch()
        head.addWidget(label("Server enabled", "caption"))
        enabled = Toggle(sp["enabled"])
        head.addWidget(enabled)
        card.body.addLayout(head)
        card.body.addWidget(label(
            "Ask me needs OfficeMind to be open; if it is closed the action is refused. "
            "Changes apply to the next tool call, no restart needed.", "caption", True))
        combos = {}
        for category, (title, desc) in CATEGORY_TEXT.items():
            row = QHBoxLayout()
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(label(title, "h3"))
            text.addWidget(label(desc, "caption", True))
            row.addLayout(text, 1)
            combo = QComboBox()
            for mode in gate.MODES:
                combo.addItem(MODE_LABELS[mode], mode)
            combo.setCurrentIndex(gate.MODES.index(sp["default"][category]))
            combo.currentIndexChanged.connect(lambda *_: self._save(spec.id))
            row.addWidget(combo)
            card.body.addLayout(row)
            combos[category] = combo
        card.body.addWidget(label("Only allow files inside these folders (one per line, empty = any)", "fieldLabel"))
        dirs = QPlainTextEdit("\n".join(sp["allowed_dirs"]))
        dirs.setFixedHeight(70)
        dirs.setPlaceholderText(r"C:\Users\me\Documents\AI Workspace")
        card.body.addWidget(dirs)
        save_dirs = IconButton("tick", "Save folders", "", 14)
        save_dirs.clicked.connect(lambda: self._save(spec.id))
        card.body.addWidget(save_dirs, 0, Qt.AlignmentFlag.AlignLeft)
        enabled.toggled.connect(lambda *_: self._save(spec.id))
        self._rows[spec.id] = {"enabled": enabled, "combos": combos, "dirs": dirs,
                               "tools": dict(sp["tools"])}
        return card

    def _save(self, server_id: str):
        row = self._rows[server_id]
        policy = gate.load_policy(self.home)
        policy.pop("_corrupt", None)
        policy.setdefault("servers", {})[server_id] = {
            "enabled": row["enabled"].isChecked(),
            "default": {c: combo.currentData() for c, combo in row["combos"].items()},
            "tools": row["tools"],  # per-tool overrides edited in policy.json are preserved
            "allowed_dirs": [d.strip() for d in row["dirs"].toPlainText().splitlines() if d.strip()],
        }
        try:
            gate.save_policy(policy, self.home)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save permissions", str(exc))

    def show_pending(self, items: list[dict], on_decide):
        while self.pending_list.count():
            widget = self.pending_list.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        self.pending_empty.setVisible(not items)
        for request in items:
            box = QFrame(objectName="Card")
            row = QVBoxLayout(box)
            row.setContentsMargins(12, 10, 12, 10)
            row.setSpacing(6)
            title = QHBoxLayout()
            title.addWidget(label(f"{request.get('app', '')}: {request.get('tool', '')}", "h3"))
            category = request.get("category", "write")
            title.addWidget(Badge(CATEGORY_TEXT.get(category, (category,))[0],
                                  CATEGORY_TONE.get(category, "warn")))
            title.addStretch()
            row.addLayout(title)
            for key, value in (request.get("args") or {}).items():
                row.addWidget(label(f"{key}: {value}", "caption", True))
            buttons = FlowLayout(spacing=8, row_spacing=6)
            for text, variant, decision in (("Approve", "success", "approve"),
                                            ("Approve for session", "ghost", "approve_session"),
                                            ("Deny", "danger", "deny")):
                button = IconButton("", text, variant)
                button.clicked.connect(lambda _=False, i=request["id"], d=decision: on_decide(i, d))
                buttons.addWidget(button)
            row.addLayout(buttons)
            self.pending_list.addWidget(box)


# ------------------------------------------------------------------ tab 4
class ActivityTab(QWidget):
    def __init__(self, home: Path):
        super().__init__()
        self.home = home
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        bar = QHBoxLayout()
        bar.addWidget(label("Every tool call an AI agent made, newest first.", "muted"))
        bar.addStretch()
        refresh = IconButton("refresh", "Refresh", "ghost", 14)
        refresh.clicked.connect(self.refresh)
        bar.addWidget(refresh)
        col.addLayout(bar)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Time", "Server", "Tool", "Type", "Result", "Why"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(360)
        col.addWidget(self.table)

    def refresh(self):
        events = gate.tail_events(200, self.home)
        self.table.setRowCount(len(events))
        for r, e in enumerate(events):
            values = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.get("ts", 0))),
                      e.get("server", ""), e.get("tool", ""), e.get("category", ""),
                      e.get("outcome", ""), e.get("reason", "")]
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 2:
                    item.setToolTip(json.dumps(e.get("args", {}), indent=2, ensure_ascii=False))
                self.table.setItem(r, c, item)


# ------------------------------------------------------------------ page
class McpPage(QWidget):
    pending_changed = Signal(int)

    def __init__(self, home: Path | None = None, settings: QSettings | None = None):
        super().__init__()
        self.home = Path(home) if home else default_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings = settings or QSettings("OfficeMind", "OfficeMindAI")
        self._prompted: set[str] = set()
        self._dialog: ApprovalDialog | None = None
        self._pending_ids: tuple[str, ...] = ()

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(16)
        self.head = PageHeader(
            "MCP Servers",
            "Connect AI agents such as Claude to Word and other Office apps on this PC. "
            "Every action is checked against your permissions.")
        col.addWidget(self.head)
        self.chips = Chips(TABS, TABS[0])
        row = QHBoxLayout()
        row.addWidget(self.chips)
        row.addStretch()
        col.addLayout(row)

        self.stack = QStackedWidget()
        self.config_tab = ConfigTab(self.home)
        self.servers_tab = ServersTab(self.home)
        self.permissions_tab = PermissionsTab(self.home, self.settings)
        self.activity_tab = ActivityTab(self.home)
        for tab in (self.config_tab, self.servers_tab, self.permissions_tab, self.activity_tab):
            self.stack.addWidget(tab)
        col.addWidget(self.stack, 1)
        self.chips.changed.connect(self._on_tab)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrolled(inner))

        # Heartbeat tells servers OfficeMind is running (so approvals can be answered).
        self._ticks = 0
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._tick()

    def _on_tab(self, name: str):
        index = TABS.index(name)
        self.stack.setCurrentIndex(index)
        if name == "Activity":
            self.activity_tab.refresh()

    def show_tab(self, name: str):
        self.chips.buttons[name].setChecked(True)
        self._on_tab(name)

    # ---- polling
    def _tick(self):
        self._ticks += 1
        if self._ticks % 2 == 1:
            try:
                gate.touch_heartbeat(self.home)
            except OSError:
                pass
        pending = gate.list_pending(self.home)
        ids = tuple(p["id"] for p in pending)
        if ids != self._pending_ids:
            self._pending_ids = ids
            self.permissions_tab.show_pending(pending, self.decide)
            self.pending_changed.emit(len(pending))
            self.head.sub_label.setText(
                f"{len(pending)} action(s) waiting for your approval." if pending else
                "Connect AI agents such as Claude to Word and other Office apps on this PC. "
                "Every action is checked against your permissions.")
        if self.settings.value("mcp/autoPrompt", True, type=bool) and self._dialog is None:
            fresh = next((p for p in pending if p["id"] not in self._prompted), None)
            if fresh:
                self._prompted.add(fresh["id"])
                self._dialog = ApprovalDialog(fresh, self.window())
                self._dialog.decided.connect(self.decide)
                self._dialog.finished.connect(self._dialog_closed)
                self._dialog.show()
                self._dialog.raise_()
                self._dialog.activateWindow()
        if self.stack.currentWidget() is self.activity_tab and self._ticks % 3 == 0:
            self.activity_tab.refresh()

    def _dialog_closed(self, _result):
        dialog, self._dialog = self._dialog, None
        if dialog:
            dialog.deleteLater()

    def decide(self, request_id: str, decision: str):
        try:
            gate.decide(request_id, decision, self.home)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Could not record decision", str(exc))
            return
        if self._dialog is not None and self._dialog.request.get("id") == request_id:
            self._dialog.accept()
        self._pending_ids = ()
        self._tick()
