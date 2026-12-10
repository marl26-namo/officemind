"""Project start screen: choose, create or restore a project after sign-in.

This replaces the first-run wizard. The account sign-in is handled by the
company authentication API; this screen only works with project folders on the
computer. Each project keeps its own password.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget,
)

from ...services.workspace import (
    Workspace, WorkspaceError, discover_workspaces, password_problem,
)
from ..components import FormField, link_button
from ..widgets import Card, IconButton, IconLabel, LogoMark, divider, label, scrolled
from ..workspace_dialogs import (
    OpenWorkspaceDialog, RestoreBackupDialog, set_workspace_root, workspace_root,
)


class NewProjectDialog(QDialog):
    """Create one encrypted project folder: name, place and password."""

    def __init__(self, root: Path | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New project")
        self.setMinimumWidth(480)
        self.setModal(True)
        self.root = Path(root) if root else workspace_root()
        self.workspace: Workspace | None = None

        column = QVBoxLayout(self)
        column.setContentsMargins(26, 24, 26, 22)
        column.setSpacing(12)
        column.addWidget(label("Create a project", "h2"))
        column.addWidget(label(
            "A project is one encrypted folder. Its password is separate from your "
            "sign-in password and cannot be recovered.", "caption", True))

        self.name = FormField("Project name", "e.g. Northstar Studio", "folder")
        column.addWidget(self.name)

        self.location = label("", "caption", True)
        column.addWidget(self.location)
        change = link_button("Change location…")
        change.clicked.connect(self._choose_location)
        column.addWidget(change)

        self.password = FormField("Project password", "At least 8 characters", "key",
                                  password=True)
        self.confirm = FormField("Confirm password", "", "key", password=True)
        column.addWidget(self.password)
        column.addWidget(self.confirm)

        self.error = label("", "error", True)
        self.error.hide()
        column.addWidget(self.error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = IconButton("", "Cancel", "outline", 13)
        cancel.clicked.connect(self.reject)
        self.create_button = IconButton("check", "Create project", "primary", 13)
        self.create_button.clicked.connect(self._create)
        buttons.addWidget(cancel)
        buttons.addWidget(self.create_button)
        column.addLayout(buttons)
        self._update_location()

    def _update_location(self) -> None:
        self.location.setText(f"Saved in: {self.root}")

    def _choose_location(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Where should projects be saved?",
            str(self.root if self.root.exists() else Path.home()))
        if chosen:
            self.root = Path(chosen)
            self._update_location()

    def _fail(self, field, text: str) -> None:
        field.set_invalid(True)
        field.setFocus()
        self.error.setText(text)
        self.error.show()

    def _create(self) -> None:
        name = self.name.text().strip()
        if not name:
            self._fail(self.name, "Enter a project name.")
            return
        try:
            Workspace.folder_for(self.root, name)
        except WorkspaceError:
            self._fail(self.name, "Use letters or numbers in the name.")
            return
        if Workspace.exists(self.root, name):
            self._fail(self.name, f"A project named “{name}” already exists here.")
            return
        problem = password_problem(self.password.text())
        if problem:
            self._fail(self.password, problem)
            return
        if self.password.text() != self.confirm.text():
            self._fail(self.confirm, "The two passwords do not match.")
            return
        try:
            self.workspace = Workspace.create(self.root, name, self.password.text())
        except WorkspaceError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


class ProjectStartPage(QWidget):
    """The screen after sign-in: pick a project, make one, or restore a backup."""

    opened = Signal(object)          # a Workspace the app should open
    signed_out = Signal()

    def __init__(self, root: Path | None = None):
        super().__init__()
        self.root = Path(root) if root else workspace_root()
        self.user: dict = {}
        self._cards: list[QWidget] = []

        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(40, 30, 40, 36)
        column.setSpacing(18)

        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(LogoMark(32))
        head.addWidget(label("OfficeMind", "brand"))
        head.addStretch()
        self.user_label = label("", "caption")
        head.addWidget(self.user_label)
        self.sign_out_button = IconButton("logout", "Sign out", "ghost", 13)
        self.sign_out_button.clicked.connect(self._sign_out)
        head.addWidget(self.sign_out_button)
        column.addLayout(head)

        column.addWidget(label("Choose a project", "h1"))
        column.addWidget(label(
            "Open a project on this computer, create a new one, or restore a backup. "
            "Each project has its own password.", "muted", True))

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.new_button = IconButton("plus", "New project", "primary", 14)
        self.new_button.clicked.connect(self._new_project)
        self.restore_button = IconButton("refresh", "Restore from backup", "outline", 14)
        self.restore_button.clicked.connect(self._restore)
        self.folder_button = IconButton("folder", "Change folder", "ghost", 14)
        self.folder_button.clicked.connect(self._change_folder)
        for button in (self.new_button, self.restore_button, self.folder_button):
            actions.addWidget(button)
        actions.addStretch()
        column.addLayout(actions)

        card = Card(22, 10)
        card.body.addWidget(label("Projects on this computer", "h2"))
        self.folder_label = label("", "caption", True)
        card.body.addWidget(self.folder_label)
        card.body.addWidget(divider())
        self.list_box = QWidget()
        self.list_column = QVBoxLayout(self.list_box)
        self.list_column.setContentsMargins(0, 0, 0, 0)
        self.list_column.setSpacing(8)
        card.body.addWidget(self.list_box)
        self.empty = label(
            "No projects here yet. Choose New project to make the first one.", "muted", True)
        card.body.addWidget(self.empty)
        column.addWidget(card)
        column.addStretch()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrolled(inner))
        self.refresh()

    # -- state -----------------------------------------------------------
    def set_user(self, user: dict | None) -> None:
        self.user = dict(user or {})
        name = self.user.get("full_name") or self.user.get("email") or ""
        self.user_label.setText(name)

    def refresh(self) -> None:
        for widget in self._cards:
            widget.deleteLater()
        self._cards = []
        while self.list_column.count():
            item = self.list_column.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()
        self.folder_label.setText(str(self.root))
        found = discover_workspaces(self.root)
        for name, path in found:
            self.list_column.addWidget(self._row(name, path))
        self.empty.setVisible(not found)

    def _row(self, name: str, path: Path) -> QWidget:
        row = QFrame()
        row.setObjectName("ProjectRow")
        line = QHBoxLayout(row)
        line.setContentsMargins(14, 10, 12, 10)
        line.setSpacing(12)
        line.addWidget(IconLabel("folder", 18, "text2"))
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label(name, "h3"))
        titles.addWidget(label(str(path), "caption", True))
        line.addLayout(titles, 1)
        open_button = IconButton("arrow-right", "Open", "outline", 13)
        open_button.clicked.connect(lambda _=False, p=path: self._open(p))
        line.addWidget(open_button)
        self._cards.append(row)
        return row

    # -- actions ---------------------------------------------------------
    def _open(self, path: Path) -> None:
        dialog = OpenWorkspaceDialog(root=self.root, folder=str(path), parent=self)
        if dialog.exec() and dialog.workspace is not None:
            self.opened.emit(dialog.workspace)

    def _new_project(self) -> None:
        dialog = NewProjectDialog(self.root, self)
        if dialog.exec() and dialog.workspace is not None:
            self.opened.emit(dialog.workspace)

    def _restore(self) -> None:
        dialog = RestoreBackupDialog(root=self.root, parent=self)
        if dialog.exec() and dialog.workspace is not None:
            self.opened.emit(dialog.workspace)

    def _change_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Where are your projects saved?",
            str(self.root if self.root.exists() else Path.home()))
        if chosen:
            self.root = Path(chosen)
            set_workspace_root(self.root)
            self.refresh()

    def _sign_out(self) -> None:
        self.signed_out.emit()
