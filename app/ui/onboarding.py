"""Mock sign-in and workspace onboarding screens."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from .widgets import Card, IconButton, IconLabel, LogoMark, label


def _is_valid_email(value: str) -> bool:
    return re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value.strip()) is not None


class OnboardingPage(QWidget):
    navigate = Signal(str)

    def __init__(self, back_target: str | None = None):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(34, 24, 34, 28)
        root.setSpacing(0)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        brand.addWidget(LogoMark(30))
        brand.addWidget(label("OfficeMind", "brand"))
        brand.addStretch()
        if back_target:
            back = IconButton("chevron-left", "Back", "ghost", 14)
            back.clicked.connect(lambda: self.navigate.emit(back_target))
            brand.addWidget(back)
        root.addLayout(brand)
        root.addStretch(1)

        self.card = Card(26, 16)
        self.card.setMaximumWidth(490)
        root.addWidget(self.card, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

class WelcomePage(OnboardingPage):
    login_requested = Signal()
    register_requested = Signal()

    def __init__(self):
        super().__init__()
        self.card.body.addWidget(label("WELCOME TO OFFICEMIND", "section"))
        self.card.body.addWidget(label("Make room for\nmeaningful work.", "heroTitle"))
        self.card.body.addWidget(label(
            "Bring your apps, AI, and everyday workflows together in one calm workspace.",
            "subtitle", True))
        self.card.body.addSpacing(8)
        self.continue_button = IconButton("arrow-right", "Continue with email", "primary", 15)
        self.continue_button.clicked.connect(self.login_requested.emit)
        self.card.body.addWidget(self.continue_button)
        self.create_button = IconButton("", "Create an account", "ghost")
        self.create_button.clicked.connect(self.register_requested.emit)
        self.card.body.addWidget(self.create_button)
        self.card.body.addWidget(label(
            "A simple way to bring your tools and teams into focus.",
            "caption", True))


class LoginPage(OnboardingPage):
    authenticated = Signal(str)
    register_requested = Signal()

    def __init__(self):
        super().__init__("welcome")
        self.card.body.addWidget(label("WELCOME BACK", "section"))
        self.card.body.addWidget(label("Sign in to OfficeMind", "title"))
        self.card.body.addWidget(label(
            "Use any email and password to preview the workspace flow.",
            "subtitle", True))

        self.email = QLineEdit()
        self.email.setObjectName("LoginEmail")
        self.email.setPlaceholderText("name@company.com")
        self.email.setClearButtonEnabled(True)
        self.card.body.addWidget(label("Email address", "h3"))
        self.card.body.addWidget(self.email)

        password_heading = QHBoxLayout()
        password_heading.addWidget(label("Password", "h3"))
        password_heading.addStretch()
        self.forgot_button = IconButton("", "Forgot password?", "ghost")
        self.forgot_button.clicked.connect(self._show_mock_reset)
        password_heading.addWidget(self.forgot_button)
        self.card.body.addLayout(password_heading)
        self.password = QLineEdit()
        self.password.setObjectName("LoginPassword")
        self.password.setPlaceholderText("Enter your password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self._submit)
        self.card.body.addWidget(self.password)

        remember_row = QHBoxLayout()
        self.remember = QCheckBox("Remember me")
        remember_row.addWidget(self.remember)
        remember_row.addStretch()
        self.card.body.addLayout(remember_row)
        self.message = label("", "error", True)
        self.message.hide()
        self.card.body.addWidget(self.message)

        self.submit_button = IconButton("arrow-right", "Sign in", "primary", 15)
        self.submit_button.clicked.connect(self._submit)
        self.card.body.addWidget(self.submit_button)
        footer = QHBoxLayout()
        footer.addWidget(label("New to OfficeMind?", "muted"))
        self.register_button = IconButton("", "Create an account", "ghost")
        self.register_button.clicked.connect(self.register_requested.emit)
        footer.addWidget(self.register_button)
        footer.addStretch()
        self.card.body.addLayout(footer)
        self.card.body.addWidget(label(
            "Preview mode only. No credentials are sent or stored.",
            "caption", True))

    def _submit(self):
        email = self.email.text().strip()
        if not _is_valid_email(email):
            self._show_error("Enter a valid email address.")
            self.email.setFocus()
            return
        if not self.password.text():
            self._show_error("Enter your password to continue.")
            self.password.setFocus()
            return
        self.message.hide()
        self.authenticated.emit(email)

    def _show_error(self, text: str):
        self.message.setText(text)
        self.message.show()

    def _show_mock_reset(self):
        self._show_error("Password recovery is a preview interaction; no email was sent.")


class RegistrationPage(OnboardingPage):
    registered = Signal(str, str)
    login_requested = Signal()

    def __init__(self):
        super().__init__("welcome")
        self.card.body.addWidget(label("GET STARTED", "section"))
        self.card.body.addWidget(label("Create your account", "title"))
        self.card.body.addWidget(label(
            "Set up a profile to personalize your workspace.",
            "subtitle", True))

        self.full_name = QLineEdit()
        self.full_name.setObjectName("RegistrationName")
        self.full_name.setPlaceholderText("Your full name")
        self.card.body.addWidget(label("Full name", "h3"))
        self.card.body.addWidget(self.full_name)

        self.email = QLineEdit()
        self.email.setObjectName("RegistrationEmail")
        self.email.setPlaceholderText("name@company.com")
        self.card.body.addWidget(label("Email address", "h3"))
        self.card.body.addWidget(self.email)

        self.password = QLineEdit()
        self.password.setObjectName("RegistrationPassword")
        self.password.setPlaceholderText("At least 8 characters")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.card.body.addWidget(label("Password", "h3"))
        self.card.body.addWidget(self.password)

        self.confirm_password = QLineEdit()
        self.confirm_password.setObjectName("RegistrationConfirmPassword")
        self.confirm_password.setPlaceholderText("Re-enter your password")
        self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password.returnPressed.connect(self._submit)
        self.card.body.addWidget(label("Confirm password", "h3"))
        self.card.body.addWidget(self.confirm_password)

        self.message = label("", "error", True)
        self.message.hide()
        self.card.body.addWidget(self.message)
        self.submit_button = IconButton("arrow-right", "Create account", "primary", 15)
        self.submit_button.clicked.connect(self._submit)
        self.card.body.addWidget(self.submit_button)
        footer = QHBoxLayout()
        footer.addWidget(label("Already have an account?", "muted"))
        self.login_button = IconButton("", "Sign in", "ghost")
        self.login_button.clicked.connect(self.login_requested.emit)
        footer.addWidget(self.login_button)
        footer.addStretch()
        self.card.body.addLayout(footer)
        self.card.body.addWidget(label(
            "Preview mode only. This form does not create an account.",
            "caption", True))

    def _submit(self):
        name = self.full_name.text().strip()
        email = self.email.text().strip()
        password = self.password.text()
        if not name:
            self._show_error("Enter your name.")
            self.full_name.setFocus()
        elif not _is_valid_email(email):
            self._show_error("Enter a valid email address.")
            self.email.setFocus()
        elif len(password) < 8:
            self._show_error("Choose a password with at least 8 characters.")
            self.password.setFocus()
        elif password != self.confirm_password.text():
            self._show_error("The passwords do not match.")
            self.confirm_password.setFocus()
        else:
            self.message.hide()
            self.registered.emit(name, email)

    def _show_error(self, text: str):
        self.message.setText(text)
        self.message.show()


class WorkspaceSelectionPage(OnboardingPage):
    personal_selected = Signal()
    organization_selected = Signal()

    def __init__(self):
        super().__init__("back")
        self.greeting = label("Choose your workspace", "title")
        self.card.body.addWidget(label("ONE LAST STEP", "section"))
        self.card.body.addWidget(self.greeting)
        self.card.body.addWidget(label(
            "Start with a personal space or set up a shared organisation.",
            "subtitle", True))
        self.personal_button = self._choice(
            "user", "Personal workspace",
            "A private space for your own projects and automations.")
        self.organization_button = self._choice(
            "users", "Organisation workspace",
            "A shared place for your team, apps, and workflows.")
        self.personal_button.clicked.connect(self.personal_selected.emit)
        self.organization_button.clicked.connect(self.organization_selected.emit)
        self.card.body.addWidget(self.personal_button)
        self.card.body.addWidget(self.organization_button)
        self.card.body.addWidget(label(
            "You can create additional workspaces later.",
            "caption", True))

    @staticmethod
    def _choice(icon_name: str, title: str, description: str) -> IconButton:
        button = IconButton("", "", "")
        button.setObjectName("WorkspaceChoice")
        button.setMinimumHeight(78)
        row = QHBoxLayout(button)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(12)
        row.addWidget(IconLabel(icon_name, 24, "accent"))
        copy = QVBoxLayout()
        copy.setSpacing(3)
        copy.addWidget(label(title, "h3"))
        copy.addWidget(label(description, "caption", True))
        row.addLayout(copy, 1)
        row.addWidget(IconLabel("chevron-right", 16, "text3"))
        return button


class OrganizationOnboardingPage(OnboardingPage):
    completed = Signal(dict)

    def __init__(self):
        super().__init__("workspace")
        self.card.body.addWidget(label("ORGANISATION SETUP", "section"))
        self.card.body.addWidget(label("Bring your team together", "title"))
        self.card.body.addWidget(label(
            "Add a few details to personalize your shared workspace.",
            "subtitle", True))
        self.organization_name = QLineEdit()
        self.organization_name.setObjectName("OrganizationName")
        self.organization_name.setPlaceholderText("e.g. Northstar Studio")
        self.card.body.addWidget(label("Organisation name", "h3"))
        self.card.body.addWidget(self.organization_name)

        self.industry = QComboBox()
        self.industry.setObjectName("OrganizationIndustry")
        self.industry.addItems([
            "Select an industry", "Professional services", "Finance",
            "Technology", "Healthcare", "Education", "Other",
        ])
        self.card.body.addWidget(label("Industry", "h3"))
        self.card.body.addWidget(self.industry)

        self.team_size = QComboBox()
        self.team_size.setObjectName("OrganizationTeamSize")
        self.team_size.addItems(["Just me", "2-10 people", "11-50 people", "51+ people"])
        self.card.body.addWidget(label("Team size", "h3"))
        self.card.body.addWidget(self.team_size)

        self.invites = QLineEdit()
        self.invites.setObjectName("OrganizationInvites")
        self.invites.setPlaceholderText("teammate@company.com, ...")
        self.card.body.addWidget(label("Invite teammates (optional)", "h3"))
        self.card.body.addWidget(self.invites)
        self.message = label("", "error", True)
        self.message.hide()
        self.card.body.addWidget(self.message)
        self.finish_button = IconButton("arrow-right", "Create workspace", "primary", 15)
        self.finish_button.clicked.connect(self._submit)
        self.card.body.addWidget(self.finish_button)
        self.card.body.addWidget(label(
            "Preview mode only. No organisation or invitations are created.",
            "caption", True))

    def _submit(self):
        name = self.organization_name.text().strip()
        if not name:
            self.message.setText("Enter an organisation name.")
            self.message.show()
            self.organization_name.setFocus()
            return
        invites = [
            address.strip() for address in self.invites.text().split(",")
            if address.strip()
        ]
        invalid = [address for address in invites if not _is_valid_email(address)]
        if invalid:
            self.message.setText(f"Check this email address: {invalid[0]}")
            self.message.show()
            self.invites.setFocus()
            return
        self.message.hide()
        self.completed.emit({
            "kind": "organization",
            "name": name,
            "industry": self.industry.currentText(),
            "team_size": self.team_size.currentText(),
            "invites": invites,
        })


class BrandPanel(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("OnboardingBrandPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 34, 36, 34)
        layout.setSpacing(0)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        brand.addWidget(LogoMark(38))
        brand.addWidget(label("OfficeMind", "brand"))
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(72)

        layout.addWidget(label("WORK SMARTER, TOGETHER", "authEyebrow"))
        layout.addSpacing(16)
        layout.addWidget(label(
            "Make your\ntools work\nas one.", "heroTitle"))
        layout.addSpacing(14)
        layout.addWidget(label(
            "Bring AI and the apps you already use into one thoughtful workspace.",
            "subtitle", True))
        layout.addSpacing(34)

        callout = QFrame()
        callout.setObjectName("OnboardingCallout")
        callout_layout = QVBoxLayout(callout)
        callout_layout.setContentsMargins(18, 16, 18, 16)
        callout_layout.setSpacing(13)
        callout_layout.addWidget(label("A better way to work", "h3"))
        for glyph, text in (
            ("sparkles", "AI that fits your workflow"),
            ("link", "Your everyday apps, connected"),
            ("shield", "Your workspace, your control"),
        ):
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(IconLabel(glyph, 18, "accent"))
            row.addWidget(label(text, "muted"))
            row.addStretch()
            callout_layout.addLayout(row)
        layout.addWidget(callout)
        layout.addStretch()
        layout.addWidget(label("AI-powered work, made more human.", "caption"))


class OnboardingWindow(QMainWindow):
    """Local mock flow; no authentication or workspace data is persisted."""

    completed = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Welcome to OfficeMind")
        self.setMinimumSize(720, 620)
        self.resize(1120, 760)
        self.user_name = ""
        self.user_email = ""
        self._previous_auth_screen = "login"

        root = QWidget()
        root.setObjectName("Root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.brand_panel = BrandPanel()
        self.brand_panel.setFixedWidth(360)
        layout.addWidget(self.brand_panel)

        self.stack = QStackedWidget()
        self.stack.setObjectName("OnboardingStack")
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.welcome = WelcomePage()
        self.login = LoginPage()
        self.registration = RegistrationPage()
        self.workspace = WorkspaceSelectionPage()
        self.organization = OrganizationOnboardingPage()
        self.pages = {
            "welcome": self.welcome,
            "login": self.login,
            "registration": self.registration,
            "workspace": self.workspace,
            "organization": self.organization,
        }
        self._scroll_pages = {}
        for name, page in self.pages.items():
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self._scroll_pages[name] = scroll
            self.stack.addWidget(scroll)

        self.welcome.login_requested.connect(lambda: self._show_page("login"))
        self.welcome.register_requested.connect(self._show_registration)
        self.login.register_requested.connect(self._show_registration)
        self.login.authenticated.connect(self._on_login)
        self.registration.login_requested.connect(lambda: self._show_page("login"))
        self.registration.registered.connect(self._on_registration)
        self.workspace.navigate.connect(self._show_page)
        self.workspace.personal_selected.connect(self._finish_personal)
        self.workspace.organization_selected.connect(
            lambda: self._show_page("organization"))
        self.organization.navigate.connect(self._show_page)
        self.organization.completed.connect(self._finish_organization)
        self._show_page("welcome")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.brand_panel.setVisible(self.width() >= 900)
        if self.width() >= 900:
            self.brand_panel.setFixedWidth(min(390, max(300, int(self.width() * 0.34))))

    @property
    def current_page(self) -> str:
        for name, scroll in self._scroll_pages.items():
            if self.stack.currentWidget() is scroll:
                return name
        return ""

    def _show_page(self, name: str):
        if name == "back":
            name = self._previous_auth_screen
        if name not in self._scroll_pages:
            return
        self.stack.setCurrentWidget(self._scroll_pages[name])

    def _show_registration(self):
        self._previous_auth_screen = "registration"
        self._show_page("registration")

    def _on_login(self, email: str):
        self.user_email = email
        self.user_name = email.split("@", 1)[0].replace(".", " ").replace("_", " ").title()
        self.workspace.greeting.setText(f"Welcome, {self.user_name}")
        self._previous_auth_screen = "login"
        self._show_page("workspace")

    def _on_registration(self, name: str, email: str):
        self.user_name = name
        self.user_email = email
        self.workspace.greeting.setText(f"Welcome, {name}")
        self._previous_auth_screen = "registration"
        self._show_page("workspace")

    def _finish_personal(self):
        self.completed.emit({
            "kind": "personal",
            "name": f"{self.user_name}'s workspace" if self.user_name else "Personal workspace",
            "user_name": self.user_name,
            "user_email": self.user_email,
        })

    def _finish_organization(self, details: dict):
        details["user_name"] = self.user_name
        details["user_email"] = self.user_email
        self.completed.emit(details)
