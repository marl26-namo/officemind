"""Onboarding window: sign in / create account, then the setup wizard."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget

from app.ui.auth import LoginPage, RegistrationPage
from app.ui.theme import stylesheet, theme
from app.ui.widgets import FadeStackedWidget

from .wizard import SetupWizard


class OnboardingWindow(QMainWindow):
    """Local mock flow; no authentication or workspace data is persisted."""

    completed = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Welcome to OfficeMind")
        self.setMinimumSize(560, 480)
        self.resize(1200, 800)
        self.user_name = ""
        self.user_email = ""
        self.setup: SetupWizard | None = None
        self._previous_auth_screen = "login"
        self._settings = QSettings("OfficeMind", "OfficeMindAI")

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
        self.pages = {"login": self.login, "registration": self.registration}
        for page in self.pages.values():
            self.stack.addWidget(page)

        self.login.register_requested.connect(lambda: self._show_page("registration"))
        self.login.authenticated.connect(self._on_login)
        self.registration.login_requested.connect(lambda: self._show_page("login"))
        self.registration.registered.connect(self._on_registration)

        saved = self._settings.value("theme", "dark")
        theme.changed.connect(self._on_theme)
        theme.set_theme(saved if saved in ("dark", "light") else "dark")
        self._apply_theme()
        self._show_page("login")

    # -- navigation -------------------------------------------------------------
    @property
    def current_page(self) -> str:
        current = self.stack.currentWidget()
        if current is self.setup and self.setup is not None:
            return "setup"
        for name, page in self.pages.items():
            if current is page:
                return name
        return ""

    def _show_page(self, name: str) -> None:
        if name in self.pages:
            self._previous_auth_screen = name
            self.stack.setCurrentWidget(self.pages[name])

    def _open_setup(self, name: str, email: str) -> None:
        self.user_name, self.user_email = name, email
        if self.setup is not None:
            self.stack.removeWidget(self.setup)
            self.setup.deleteLater()
        self.setup = SetupWizard(name, email)
        self.setup.completed.connect(self.completed.emit)
        self.setup.exit_requested.connect(lambda: self._show_page(self._previous_auth_screen))
        self.stack.addWidget(self.setup)
        self.stack.setCurrentWidget(self.setup)

    def _on_login(self, email: str) -> None:
        name = email.split("@", 1)[0].replace(".", " ").replace("_", " ").title()
        self._previous_auth_screen = "login"
        self._open_setup(name, email)

    def _on_registration(self, name: str, email: str) -> None:
        self._previous_auth_screen = "registration"
        self._open_setup(name, email)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        theme.set_window_width(self.width())

    # -- theme ------------------------------------------------------------------
    def _on_theme(self, name: str) -> None:
        if not self.isVisible():     # the dashboard owns the stylesheet once it is open
            return
        self._settings.setValue("theme", name)
        self._apply_theme()

    def _apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(stylesheet(theme.t))
        for widget in self.findChildren(QWidget):
            refresh = getattr(widget, "refresh_theme", None)
            if callable(refresh):
                refresh()
            widget.update()
