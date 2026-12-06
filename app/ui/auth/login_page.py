"""Sign-in screen."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout

from app.ui.components import FormField, link_button, primary_button
from app.ui.widgets import label

from .base import AuthPage
from .validation import is_valid_email


class LoginPage(AuthPage):
    authenticated = Signal(str)
    register_requested = Signal()

    def __init__(self):
        super().__init__()
        body = self.body
        body.addWidget(label("WELCOME BACK", "authEyebrow"))
        body.addWidget(label("Sign in", "authTitle"))
        body.addWidget(label(
            "Manage your agents, workflows and approvals from one calm workspace.",
            "subtitle", True))
        body.addSpacing(8)

        self.email_field = FormField("Email address", "name@company.com", "mail",
                                     name="LoginEmail")
        self.email = self.email_field.input
        body.addWidget(self.email_field)

        self.password_field = FormField("Password", "Enter your password", "lock",
                                        password=True, name="LoginPassword")
        self.password = self.password_field.input
        body.addWidget(self.password_field)
        self.email.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self._submit)

        options = QHBoxLayout()
        self.remember = QCheckBox("Remember me")
        options.addWidget(self.remember)
        options.addStretch()
        self.forgot_button = link_button("Forgot password?")
        self.forgot_button.clicked.connect(self._show_mock_reset)
        options.addWidget(self.forgot_button)
        body.addLayout(options)

        self.message = self.make_message()
        body.addWidget(self.message)

        self.submit_button = primary_button("Sign in")
        self.submit_button.clicked.connect(self._submit)
        body.addWidget(self.submit_button)

        footer = QHBoxLayout()
        footer.setSpacing(4)
        footer.addStretch()
        footer.addWidget(label("New to OfficeMind?", "muted"))
        self.register_button = link_button("Create an account")
        self.register_button.clicked.connect(self.register_requested.emit)
        footer.addWidget(self.register_button)
        footer.addStretch()
        body.addLayout(footer)

    def _submit(self):
        email = self.email.text().strip()
        if not is_valid_email(email):
            self.email_field.set_invalid(True)
            self.show_message(self.message, "Enter a valid email address.")
            self.email.setFocus()
            return
        if not self.password.text():
            self.password_field.set_invalid(True)
            self.show_message(self.message, "Enter your password to continue.")
            self.password.setFocus()
            return
        self.message.hide()
        self.email.setEnabled(False)
        self.password.setEnabled(False)
        self.forgot_button.setEnabled(False)
        self.register_button.setEnabled(False)
        self.start_submission(
            self.submit_button, lambda: self.authenticated.emit(email))

    def _show_mock_reset(self):
        self.show_message(
            self.message, "Password recovery is a preview interaction; no email was sent.",
            error=False)
