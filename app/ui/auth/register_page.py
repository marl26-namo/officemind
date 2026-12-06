"""Account creation screen."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout

from app.ui.components import FormField, StrengthMeter, link_button, primary_button
from app.ui.widgets import label

from .base import AuthPage
from .validation import is_valid_email, password_score


class RegistrationPage(AuthPage):
    registered = Signal(str, str)
    login_requested = Signal()

    def __init__(self):
        super().__init__(note="Preview mode only. This form does not create an account.")
        body = self.body
        body.setSpacing(12)
        body.addWidget(label("GET STARTED", "authEyebrow"))
        body.addWidget(label("Create your account", "authTitle"))
        body.addWidget(label("Set up a profile to personalise your workspace.", "subtitle", True))
        body.addSpacing(4)

        self.name_field = FormField("Full name", "Your full name", "user", name="RegistrationName")
        self.full_name = self.name_field.input
        body.addWidget(self.name_field)

        self.email_field = FormField("Email address", "name@company.com", "mail",
                                     name="RegistrationEmail")
        self.email = self.email_field.input
        body.addWidget(self.email_field)

        self.password_field = FormField("Password", "At least 8 characters", "lock",
                                        password=True, name="RegistrationPassword")
        self.password = self.password_field.input
        body.addWidget(self.password_field)
        self.strength = StrengthMeter()
        body.addWidget(self.strength)
        self.password.textChanged.connect(lambda text: self.strength.set_score(password_score(text)))

        self.confirm_field = FormField("Confirm password", "Re-enter your password", "lock",
                                       password=True, name="RegistrationConfirmPassword")
        self.confirm_password = self.confirm_field.input
        self.confirm_password.returnPressed.connect(self._submit)
        body.addWidget(self.confirm_field)

        self.message = self.make_message()
        body.addWidget(self.message)
        self.submit_button = primary_button("Create account")
        self.submit_button.clicked.connect(self._submit)
        body.addWidget(self.submit_button)

        footer = QHBoxLayout()
        footer.setSpacing(4)
        footer.addStretch()
        footer.addWidget(label("Already have an account?", "muted"))
        self.login_button = link_button("Sign in")
        self.login_button.clicked.connect(self.login_requested.emit)
        footer.addWidget(self.login_button)
        footer.addStretch()
        body.addLayout(footer)

    def _fail(self, field: FormField, text: str):
        field.set_invalid(True)
        self.show_message(self.message, text)
        field.setFocus()

    def _submit(self):
        name = self.full_name.text().strip()
        email = self.email.text().strip()
        password = self.password.text()
        if not name:
            self._fail(self.name_field, "Enter your name.")
        elif not is_valid_email(email):
            self._fail(self.email_field, "Enter a valid email address.")
        elif len(password) < 8:
            self._fail(self.password_field, "Choose a password with at least 8 characters.")
        elif password != self.confirm_password.text():
            self._fail(self.confirm_field, "The passwords do not match.")
        else:
            self.message.hide()
            self.full_name.setEnabled(False)
            self.email.setEnabled(False)
            self.password.setEnabled(False)
            self.confirm_password.setEnabled(False)
            self.login_button.setEnabled(False)
            self.start_submission(
                self.submit_button, lambda: self.registered.emit(name, email))
