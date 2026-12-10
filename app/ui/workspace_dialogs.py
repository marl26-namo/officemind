"""Dialogs for unlocking, restoring and protecting a workspace.

Used by the setup screens (open an existing workspace, restore from a backup) and by
Settings (change the password, restore a backup).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QLineEdit, QVBoxLayout,
)

from ..services.backup import BackupError, read_backup_info, restore_backup
from ..services.workspace import (
    BACKUP_EXTENSION, NotAWorkspace, Workspace, WorkspaceError, WorkspaceExists, WrongPassword,
    default_root, discover_workspaces, password_problem,
)
from .auth.validation import password_score
from .components import FormField, StrengthMeter
from .widgets import IconButton, label

_SETTINGS = ("OfficeMind", "OfficeMindAI")
BACKUP_FILTER = f"OfficeMind backup (*{BACKUP_EXTENSION})"


def workspace_root() -> Path:
    """The folder that holds this computer's workspaces."""
    saved = QSettings(*_SETTINGS).value("workspace_root", "")
    return Path(saved) if saved else default_root()


def set_workspace_root(path: Path | str) -> None:
    QSettings(*_SETTINGS).setValue("workspace_root", str(path))


class _Busy:
    """Show the wait cursor while a slow step (key derivation, decrypting) runs."""

    def __enter__(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def __exit__(self, *_):
        QApplication.restoreOverrideCursor()


class _BaseDialog(QDialog):
    def __init__(self, title: str, intro: str, action: str, icon: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        self.setModal(True)
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(24, 22, 24, 20)
        self.root_layout.setSpacing(12)
        self.root_layout.addWidget(label(title, "h2"))
        if intro:
            self.root_layout.addWidget(label(intro, "caption", True))
        self.content = QVBoxLayout()
        self.content.setSpacing(12)
        self.root_layout.addLayout(self.content)
        self.error = label("", "error", True)
        self.error.hide()
        self.root_layout.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch()
        cancel = IconButton("", "Cancel")
        cancel.clicked.connect(self.reject)
        self.action = IconButton(icon, action, "primary", 14)
        self.action.setDefault(True)
        self.action.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(self.action)
        self.root_layout.addLayout(row)

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
        self.adjustSize()

    def _submit(self) -> None:          # pragma: no cover - implemented by subclasses
        raise NotImplementedError


# ------------------------------------------------------------------ open
class OpenWorkspaceDialog(_BaseDialog):
    """Pick a workspace folder on this computer and unlock it with its password."""

    def __init__(self, root: Path | None = None, folder: str | Path = "", parent=None):
        super().__init__("Open a workspace",
                         "Choose a workspace folder and enter its password to unlock it.",
                         "Open", "lock", parent)
        self.workspace: Workspace | None = None
        self.root = Path(root) if root else workspace_root()

        self.choice = QComboBox()
        self.choice.setObjectName("FieldCombo")
        self.content.addWidget(label("Workspace", "fieldLabel"))
        row = QHBoxLayout()
        row.addWidget(self.choice, 1)
        browse = IconButton("folder", "Browse…", "outline", 14)
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        self.content.addLayout(row)
        self.password = FormField("Password", "Workspace password", "key", password=True)
        self.content.addWidget(self.password)

        for name, path in discover_workspaces(self.root):
            self.choice.addItem(f"{name}   —   {path}", str(path))
        if folder:
            self._add_folder(Path(folder))
        if self.choice.count() == 0:
            self.show_error(f"No workspaces were found in {self.root}. Use Browse to find one.")

    def _add_folder(self, path: Path) -> None:
        index = self.choice.findData(str(path))
        if index < 0:
            try:
                name = Workspace.read_header(path)["name"]
            except NotAWorkspace as exc:
                self.show_error(str(exc))
                return
            self.choice.addItem(f"{name}   —   {path}", str(path))
            index = self.choice.count() - 1
        self.choice.setCurrentIndex(index)
        self.show_error("")

    def _browse(self) -> None:
        start = str(self.root if self.root.exists() else Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose a workspace folder", start)
        if chosen:
            self._add_folder(Path(chosen))

    def _submit(self) -> None:
        path = self.choice.currentData()
        if not path:
            self.show_error("Choose a workspace to open.")
            return
        if not self.password.text():
            self.password.set_invalid(True)
            self.show_error("Enter the workspace password.")
            return
        try:
            with _Busy():
                self.workspace = Workspace.open(path, self.password.text())
        except WrongPassword:
            self.password.set_invalid(True)
            self.show_error("That password does not unlock this workspace.")
            return
        except WorkspaceError as exc:
            self.show_error(str(exc))
            return
        self.accept()


# ---------------------------------------------------------------- restore
class RestoreBackupDialog(_BaseDialog):
    """Choose a ``.omb`` backup, enter its password and restore the whole workspace."""

    def __init__(self, root: Path | None = None, backup: str | Path = "",
                 open_folder: str = "", parent=None):
        super().__init__(
            "Restore from a backup",
            "Restoring brings back the whole organisation folder: workflows, agents, "
            "documents, settings and the database connections.",
            "Restore", "refresh", parent)
        self.workspace: Workspace | None = None
        self.root = Path(root) if root else workspace_root()
        self.open_folder = open_folder        # folder of the workspace open right now, if any
        self._folder_name: str | None = None

        self.content.addWidget(label("Backup file", "fieldLabel"))
        row = QHBoxLayout()
        self.file = QLineEdit(placeholderText=f"Choose a {BACKUP_EXTENSION} file")
        self.file.setReadOnly(True)
        row.addWidget(self.file, 1)
        browse = IconButton("folder", "Browse…", "outline", 14)
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        self.content.addLayout(row)
        self.info = label("", "caption", True)
        self.content.addWidget(self.info)

        self.password = FormField("Password", "The password this workspace was created with",
                                  "key", password=True)
        self.content.addWidget(self.password)
        self.replace = QCheckBox()
        self.replace.hide()
        self.content.addWidget(self.replace)
        if backup:
            self._set_file(Path(backup))

    def _browse(self) -> None:
        start = str(self.root if self.root.exists() else Path.home())
        chosen, _ = QFileDialog.getOpenFileName(self, "Choose a backup", start, BACKUP_FILTER)
        if chosen:
            self._set_file(Path(chosen))

    def _set_file(self, path: Path) -> None:
        self.replace.hide()
        self.replace.setChecked(False)
        self._folder_name = None
        try:
            info = read_backup_info(path)
        except WorkspaceError as exc:
            self.file.clear()
            self.info.setText("")
            self.show_error(str(exc))
            return
        self.file.setText(str(path))
        made = info["created"].replace("T", " ")[:16]
        self.info.setText(f"{info['name']}  ·  backed up {made}")
        self.show_error("")
        folder = Workspace.folder_for(self.root, info["name"])
        if folder.exists() and any(folder.iterdir()):
            if self.open_folder and Path(self.open_folder) == folder:
                # Never replace the workspace that is open; restore it beside it.
                self._folder_name = f"{folder.name} (restored {datetime.now():%Y-%m-%d %H%M})"
                self.info.setText(self.info.text() + f"\n“{folder.name}” is open now, so the "
                                  f"backup is restored as “{self._folder_name}”.")
            else:
                self.replace.setText(f"Replace the existing “{folder.name}” folder in {self.root}")
                self.replace.show()

    def _submit(self) -> None:
        if not self.file.text():
            self.show_error("Choose a backup file.")
            return
        if not self.password.text():
            self.password.set_invalid(True)
            self.show_error("Enter the password to unlock the backup.")
            return
        try:
            with _Busy():
                self.workspace = restore_backup(
                    self.file.text(), self.password.text(), self.root,
                    replace=self.replace.isChecked(), folder_name=self._folder_name)
        except WrongPassword:
            self.password.set_invalid(True)
            self.show_error("That password does not unlock this backup.")
            return
        except WorkspaceExists as exc:
            self.replace.show()
            self.show_error(f"{exc} Tick “Replace” to overwrite it with the backup.")
            return
        except (BackupError, WorkspaceError, OSError) as exc:
            self.show_error(str(exc))
            return
        self.accept()


# -------------------------------------------------------- change password
class ChangePasswordDialog(_BaseDialog):
    def __init__(self, workspace: Workspace, parent=None):
        super().__init__("Change workspace password",
                         "The password protects every file in this workspace and its backups. "
                         "Backups made earlier still need the password they were made with.",
                         "Change password", "key", parent)
        self.workspace = workspace
        self.current = FormField("Current password", "", "lock", password=True)
        self.new = FormField("New password", "At least 8 characters", "key", password=True)
        self.meter = StrengthMeter()
        self.new.input.textChanged.connect(lambda t: self.meter.set_score(password_score(t)))
        self.confirm = FormField("Confirm new password", "", "key", password=True)
        for widget in (self.current, self.new, self.meter, self.confirm):
            self.content.addWidget(widget)

    def _submit(self) -> None:
        problem = password_problem(self.new.text())
        if problem:
            self.new.set_invalid(True)
            self.show_error(problem)
            return
        if self.new.text() != self.confirm.text():
            self.confirm.set_invalid(True)
            self.show_error("The new passwords do not match.")
            return
        try:
            with _Busy():
                self.workspace.change_password(self.current.text(), self.new.text())
        except WrongPassword:
            self.current.set_invalid(True)
            self.show_error("The current password is not correct.")
            return
        except WorkspaceError as exc:
            self.show_error(str(exc))
            return
        self.accept()

