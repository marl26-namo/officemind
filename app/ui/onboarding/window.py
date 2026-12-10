"""Start window: sign in, then choose a project.

Sign-in is a preview until the company authentication API is connected. The
signed-in person is remembered on this computer, so the next launch goes
straight to the project list. There is no setup wizard on this path.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget

from app.services.workspace import BACKUP_EXTENSION, FLOW_EXTENSION, Workspace
from app.ui.auth import LoginPage, RegistrationPage
from app.ui.pages.project_start import ProjectStartPage
from app.ui.theme import stylesheet, theme
from app.ui.widgets import FadeStackedWidget
from app.ui.workspace_dialogs import (
    OpenWorkspaceDialog, RestoreBackupDialog, workspace_root,
)

SESSION_EMAIL = "session_email"
SESSION_NAME = "session_name"


class OnboardingWindow(QMainWindow):
    """Sign in, then open, create or restore a project."""

    completed = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Welcome to OfficeMind")
        self.setMinimumSize(560, 480)
        self.resize(1200, 800)
        self.user_name = ""
        self.user_email = ""
        self._settings = QSettings("OfficeMind", "OfficeMindAI")
        # A .omb or .flow file the app was started with; handled after sign-in.
        self.pending_file = ""

        root = QWidget()
        root.setObjectName("Root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        self.stack = FadeStackedWidget()
        self.stack.setObjectName("OnboardingStack")
        layout.addWidget(self.stack)
        self.setCentralWidget(root)

        self.login = LoginPage()
        self.registration = RegistrationPage()
        self.projects = ProjectStartPage(workspace_root())
        self.projects.opened.connect(self._project_opened)
        self.projects.signed_out.connect(self._sign_out)
        self.pages = {"login": self.login, "registration": self.registration,
                      "projects": self.projects}
        for page in self.pages.values():
            self.stack.addWidget(page)

        self.login.register_requested.connect(lambda: self._show_page("registration"))
        self.login.authenticated.connect(self._on_login)
        self.registration.login_requested.connect(lambda: self._show_page("login"))
        self.registration.registered.connect(self._on_registration)

        theme.changed.connect(self._on_theme)
        self._apply_theme()

        email = str(self._settings.value(SESSION_EMAIL, "") or "")
        if email:
            name = str(self._settings.value(SESSION_NAME, "") or "")
            self._enter_projects({"email": email, "full_name": name})
        else:
            self._show_page("login")

    # -- navigation -------------------------------------------------------------
    @property
    def current_page(self) -> str:
        current = self.stack.currentWidget()
        for name, page in self.pages.items():
            if current is page:
                return name
        return ""

    def _show_page(self, name: str) -> None:
        if name in self.pages:
            self.stack.setCurrentWidget(self.pages[name])

    def _enter_projects(self, user: dict) -> None:
        self.user_email = str(user.get("email") or "")
        self.user_name = str(user.get("full_name") or "")
        self.projects.set_user(user)
        self.projects.refresh()
        self._show_page("projects")
        if self.pending_file:
            QTimer.singleShot(0, self._open_pending_file)

    def _open_pending_file(self) -> None:
        path, self.pending_file = Path(self.pending_file), ""
        if path.suffix.lower() == BACKUP_EXTENSION:
            self.restore_backup(str(path))
        elif path.suffix.lower() == FLOW_EXTENSION:
            self.open_existing_workspace(str(path.parent.parent))   # <workspace>/workflows/x.flow

    # -- sign-in ----------------------------------------------------------------
    def _remember(self, name: str, email: str) -> None:
        self._settings.setValue(SESSION_EMAIL, email)
        self._settings.setValue(SESSION_NAME, name)

    def _on_login(self, email: str) -> None:
        name = email.split("@", 1)[0].replace(".", " ").replace("_", " ").title()
        self._remember(name, email)
        self._enter_projects({"email": email, "full_name": name})

    def _on_registration(self, name: str, email: str) -> None:
        self._remember(name, email)
        self._enter_projects({"email": email, "full_name": name})

    def _sign_out(self) -> None:
        self._settings.remove(SESSION_EMAIL)
        self._settings.remove(SESSION_NAME)
        self.user_email = self.user_name = ""
        self.projects.set_user(None)
        self._show_page("login")

    # -- workspace --------------------------------------------------------------
    def open_existing_workspace(self, folder: str = "") -> None:
        dialog = OpenWorkspaceDialog(folder=folder, parent=self)
        if dialog.exec() and dialog.workspace is not None:
            self._finish(dialog.workspace, {})

    def restore_backup(self, backup: str = "") -> None:
        dialog = RestoreBackupDialog(backup=backup, parent=self)
        if dialog.exec() and dialog.workspace is not None:
            self._finish(dialog.workspace, {})

    def _project_opened(self, workspace: Workspace) -> None:
        self._finish(workspace, {})

    def _finish(self, workspace: Workspace, result: dict) -> None:
        self._settings.setValue("last_workspace", str(workspace.path))
        self.completed.emit({**result, "name": workspace.name, "workspace": workspace})

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        theme.set_window_width(self.width())

    # -- theme ------------------------------------------------------------------
    def _on_theme(self, name: str) -> None:
        if not self.isVisible():     # the dashboard owns the stylesheet once it is open
            return
        self._apply_theme()

    def _apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(stylesheet(theme.t))
        for widget in self.findChildren(QWidget):
            refresh = getattr(widget, "refresh_theme", None)
            if callable(refresh):
                refresh()
            widget.update()
