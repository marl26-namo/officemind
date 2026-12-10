"""Settings -> Workspace & Backup: where the organisation lives, its password, its backups."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QMessageBox, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...services.backup import create_backup, default_backup_name, prune_backups
from ...services.workspace import BACKUP_EXTENSION, FOLDERS, Workspace, WorkspaceError
from ..responsive import PageMargins
from ..widgets import Card, IconButton, PageHeader, divider, label, scrolled
from ..workspace_dialogs import BACKUP_FILTER, ChangePasswordDialog, RestoreBackupDialog

SCHEDULES = {"Off": None, "Daily": timedelta(days=1), "Weekly": timedelta(days=7)}
SETTINGS_FILE = "settings/backup.json"
CHECK_EVERY_MS = 15 * 60 * 1000
FOLDER_NOTES = {
    "workflows": "workflows (.flow files)", "agents": "staff and agents",
    "integrations": "connections and databases", "documents": "documents",
    "templates": "templates", "approvals": "approvals", "audit": "audit history",
    "settings": "settings",
}


def _size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{n} B"


class _BackupWorker(QThread):
    """Writes a backup off the interface thread."""

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, workspace: Workspace, destination: Path, keep: int | None = None):
        super().__init__()
        self.workspace, self.destination, self.keep = workspace, destination, keep

    def run(self) -> None:
        try:
            path = create_backup(self.workspace, self.destination)
            if self.keep and path.parent == self.workspace.backups_dir:
                prune_backups(path.parent, self.keep)
        except (WorkspaceError, OSError) as exc:
            self.failed.emit(str(exc))
            return
        self.done.emit(str(path))


class BackupPage(QWidget):
    switch_workspace = Signal(object)       # a restored Workspace the app should now open

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.workspace = workspace
        self._worker: _BackupWorker | None = None
        self._settings = {"schedule": "Off", "keep": 10, "last_auto": ""}
        if workspace is not None:
            try:
                self._settings.update(workspace.read_json(SETTINGS_FILE, {}) or {})
            except WorkspaceError:
                pass

        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(32, 28, 32, 32)
        PageMargins(self, col)
        col.setSpacing(16)
        col.addWidget(PageHeader(
            "Workspace & Backup",
            "Your whole organisation lives in one folder. Back it up, move it to another "
            "computer, and restore it with its password."))

        # ---- workspace
        card = Card(20, 8)
        card.body.addWidget(label("Workspace folder", "h2"))
        self.name_label = label("", "h3")
        self.path_label = label("", "caption", True)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.contents_label = label("", "caption", True)
        card.body.addWidget(self.name_label)
        card.body.addWidget(self.path_label)
        card.body.addWidget(self.contents_label)
        row = QHBoxLayout()
        self.open_button = IconButton("folder", "Open folder", "outline", 14)
        self.open_button.clicked.connect(self._open_folder)
        self.password_button = IconButton("key", "Change password", "outline", 14)
        self.password_button.clicked.connect(self._change_password)
        row.addWidget(self.open_button)
        row.addWidget(self.password_button)
        row.addStretch()
        card.body.addLayout(row)
        col.addWidget(card)

        # ---- backup
        card = Card(20, 8)
        card.body.addWidget(label("Back up", "h2"))
        card.body.addWidget(label(
            f"A backup is one {BACKUP_EXTENSION} file with everything in the workspace, including "
            "database connections, so restoring it reconnects the organisation. It is encrypted "
            "and needs the workspace password to open.", "caption", True))
        row = QHBoxLayout()
        self.backup_button = IconButton("download", "Back up now", "primary", 14)
        self.backup_button.clicked.connect(self._backup_now)
        self.copy_button = IconButton("upload", "Save a copy…", "outline", 14)
        self.copy_button.clicked.connect(self._save_copy)
        self.restore_button = IconButton("refresh", "Restore from a file…", "outline", 14)
        self.restore_button.clicked.connect(lambda: self._restore())
        for button in (self.backup_button, self.copy_button, self.restore_button):
            row.addWidget(button)
        row.addStretch()
        card.body.addLayout(row)
        self.status = label("", "caption", True)
        card.body.addWidget(self.status)
        card.body.addWidget(divider())

        schedule = QHBoxLayout()
        schedule.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Automatic backup", "h3"))
        titles.addWidget(label("Saved in the workspace's backups folder while OfficeMind is open.",
                               "caption", True))
        schedule.addLayout(titles, 1)
        self.schedule = QComboBox()
        self.schedule.addItems(list(SCHEDULES))
        self.schedule.setCurrentText(self._settings.get("schedule", "Off"))
        self.schedule.currentTextChanged.connect(self._schedule_changed)
        self.keep = QSpinBox()
        self.keep.setRange(1, 60)
        self.keep.setSuffix(" kept")
        self.keep.setValue(int(self._settings.get("keep", 10)))
        self.keep.valueChanged.connect(self._schedule_changed)
        schedule.addWidget(self.schedule)
        schedule.addWidget(self.keep)
        card.body.addLayout(schedule)
        col.addWidget(card)

        # ---- recent backups
        card = Card(20, 8)
        head = QHBoxLayout()
        head.addWidget(label("Backups in this workspace", "h2"), 1)
        self.show_button = IconButton("folder", "Show in folder", "ghost", 14)
        self.show_button.clicked.connect(self._open_backups_folder)
        head.addWidget(self.show_button)
        card.body.addLayout(head)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["File", "Made", "Size"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 320)
        self.table.setColumnWidth(1, 160)
        self.table.setMinimumHeight(170)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        card.body.addWidget(self.table)
        self.empty = label("No backups yet. Choose Back up now to make the first one.", "muted")
        card.body.addWidget(self.empty)
        row = QHBoxLayout()
        self.restore_selected = IconButton("refresh", "Restore selected", "outline", 14)
        self.restore_selected.clicked.connect(self._restore_selected)
        self.delete_selected = IconButton("trash", "Delete", "ghost", 14)
        self.delete_selected.clicked.connect(self._delete_selected)
        row.addWidget(self.restore_selected)
        row.addWidget(self.delete_selected)
        row.addStretch()
        card.body.addLayout(row)
        col.addWidget(card)
        col.addStretch()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrolled(inner))

        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_EVERY_MS)
        self._timer.timeout.connect(self._auto_backup_if_due)
        self._timer.start()
        QTimer.singleShot(8000, self._auto_backup_if_due)
        self._load_workspace()

    # ------------------------------------------------------------ state
    def _load_workspace(self) -> None:
        ws = self.workspace
        has = ws is not None
        for widget in (self.open_button, self.password_button, self.backup_button,
                       self.copy_button, self.show_button, self.schedule, self.keep):
            widget.setEnabled(has)
        self.restore_button.setEnabled(True)
        if has:
            self.name_label.setText(ws.name)
            self.path_label.setText(str(ws.path))
            self.contents_label.setText(
                "Contains: " + ", ".join(FOLDER_NOTES[f] for f in FOLDERS if f in FOLDER_NOTES) + ".")
        else:
            self.name_label.setText("No workspace is open")
            self.path_label.setText("Create or open a workspace from the sign-in screen.")
            self.contents_label.setText("")
        self._refresh_backups()

    def _refresh_backups(self) -> None:
        files = []
        if self.workspace is not None:
            files = sorted(self.workspace.backups_dir.glob(f"*{BACKUP_EXTENSION}"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
        self._files = files
        self.table.setRowCount(len(files))
        for row, path in enumerate(files):
            info = path.stat()
            values = (path.name, f"{datetime.fromtimestamp(info.st_mtime):%d %b %Y  %H:%M}",
                      _size(info.st_size))
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.setVisible(bool(files))
        self.empty.setVisible(not files)
        if files:
            newest = datetime.fromtimestamp(files[0].stat().st_mtime)
            self.status.setText(f"Last backup: {newest:%d %b %Y at %H:%M}.")
        else:
            self.status.setText("This workspace has not been backed up yet.")
        self._sync_buttons()

    def _selected_file(self) -> Path | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self._files[rows[0].row()] if rows and rows[0].row() < len(self._files) else None

    def _sync_buttons(self) -> None:
        selected = self._selected_file() is not None
        self.restore_selected.setEnabled(selected)
        self.delete_selected.setEnabled(selected)

    # ------------------------------------------------------------ workspace actions
    def _open_folder(self) -> None:
        if self.workspace:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.path)))

    def _open_backups_folder(self) -> None:
        if self.workspace:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.backups_dir)))

    def _change_password(self) -> None:
        if self.workspace and ChangePasswordDialog(self.workspace, self).exec():
            QMessageBox.information(
                self, "Password changed",
                "The workspace password was changed. Use the new password from now on, "
                "and to open new backups. Older backups still need the password they were made with.")

    # ------------------------------------------------------------ backing up
    def _backup_now(self) -> None:
        if not self.workspace:
            return
        destination = self.workspace.backups_dir / default_backup_name(self.workspace)
        if destination.exists():
            destination = destination.with_name(
                destination.stem + datetime.now().strftime("-%S") + destination.suffix)
        self._start(destination, notify=True)

    def _save_copy(self) -> None:
        if not self.workspace:
            return
        start = str(Path.home() / default_backup_name(self.workspace))
        chosen, _ = QFileDialog.getSaveFileName(self, "Save a copy of the backup", start, BACKUP_FILTER)
        if chosen:
            self._start(Path(chosen), notify=True, copy=True)

    def _start(self, destination: Path, notify: bool, copy: bool = False, auto: bool = False) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        keep = int(self.keep.value()) if not copy else None
        self._worker = _BackupWorker(self.workspace, destination, keep)
        self._worker.done.connect(lambda path: self._finished(path, notify, auto))
        self._worker.failed.connect(lambda message: self._failed(message, notify))
        self.backup_button.set_loading(True)
        self.status.setText("Backing up…")
        self._worker.start()

    def _finished(self, path: str, notify: bool, auto: bool) -> None:
        self.backup_button.set_loading(False)
        if auto:
            self._settings["last_auto"] = datetime.now().isoformat(timespec="seconds")
            self._save_settings()
        self._refresh_backups()
        if notify:
            QMessageBox.information(
                self, "Backup complete",
                f"The workspace was backed up to:\n{path}\n\nKeep the password safe: "
                "it is needed to restore this backup.")

    def _failed(self, message: str, notify: bool) -> None:
        self.backup_button.set_loading(False)
        self.status.setText(f"The backup failed: {message}")
        if notify:
            QMessageBox.warning(self, "Backup failed", message)

    def _save_settings(self) -> None:
        if self.workspace is None:
            return
        try:
            self.workspace.write_json(SETTINGS_FILE, self._settings)
        except (WorkspaceError, OSError):
            pass

    def _schedule_changed(self, *_args) -> None:
        self._settings["schedule"] = self.schedule.currentText()
        self._settings["keep"] = int(self.keep.value())
        self._save_settings()

    def _auto_backup_if_due(self) -> None:
        interval = SCHEDULES.get(self._settings.get("schedule", "Off"))
        if self.workspace is None or interval is None:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            last = datetime.fromisoformat(self._settings.get("last_auto") or "")
        except ValueError:
            last = datetime.min
        if datetime.now() - last >= interval:
            name = default_backup_name(self.workspace).replace(
                BACKUP_EXTENSION, f"-auto{BACKUP_EXTENSION}")
            self._start(self.workspace.backups_dir / name, notify=False, auto=True)

    def shutdown(self) -> None:
        """Let a backup in progress finish before the window closes."""
        self._timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(30000)

    # ------------------------------------------------------------ restoring
    def _restore_selected(self) -> None:
        path = self._selected_file()
        if path:
            self._restore(path)

    def _restore(self, backup: Path | None = None) -> None:
        root = self.workspace.path.parent if self.workspace else None
        dialog = RestoreBackupDialog(
            root, backup or "", str(self.workspace.path) if self.workspace else "", self)
        if dialog.exec() and dialog.workspace is not None:
            self.switch_workspace.emit(dialog.workspace)

    def _delete_selected(self) -> None:
        path = self._selected_file()
        if not path:
            return
        answer = QMessageBox.question(
            self, "Delete backup", f"Delete {path.name}? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            path.unlink(missing_ok=True)
            self._refresh_backups()
