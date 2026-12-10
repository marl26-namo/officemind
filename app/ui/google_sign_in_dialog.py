"""The "Sign in with Google" window.

One dialog runs the whole sign-in: it opens the browser, waits for Google's
answer on this computer, keeps the tokens and closes. The person never copies a
token by hand.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QMessageBox, QVBoxLayout

from ..services import google_sign_in
from .widgets import IconButton, label


class SignInWorker(QThread):
    """Runs one sign-in off the UI thread; the browser stays usable meanwhile."""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, client_id: str, client_secret: str, scopes, parent=None):
        super().__init__(parent)
        self.sign_in = google_sign_in.GoogleSignIn(
            client_id, client_secret, scopes or google_sign_in.DEFAULT_SCOPES)

    def run(self) -> None:
        try:
            self.done.emit(self.sign_in.run())
        except Exception as exc:                     # noqa: BLE001 - shown in the dialog
            self.failed.emit(str(exc))

    def cancel(self) -> None:
        self.sign_in.cancel()


class GoogleSignInDialog(QDialog):
    def __init__(self, parent=None, client_id: str = "", client_secret: str = "",
                 scopes=None):
        super().__init__(parent)
        self.tokens: dict | None = None
        self._started = False
        self.setWindowTitle("Sign in with Google")
        self.setModal(True)
        self.setMinimumWidth(470)

        column = QVBoxLayout(self)
        column.setContentsMargins(24, 22, 24, 22)
        column.setSpacing(12)
        column.addWidget(label("Sign in with Google", "h1"))
        self.note = label(
            "A browser window opens. Choose your Google account and approve access to "
            "Google Sheets. Then come back here.", "muted", True)
        column.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch()
        self.close_button = IconButton("", "Cancel", "outline", 13)
        self.close_button.clicked.connect(self._cancel)
        row.addWidget(self.close_button)
        column.addLayout(row)

        self.worker = SignInWorker(client_id, client_secret, scopes, self)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._started:
            self._started = True
            self.worker.start()

    def _finished(self, tokens: dict) -> None:
        self.tokens = tokens
        self.accept()

    def _failed(self, message: str) -> None:
        self.note.setText(message)
        self.close_button.setText("Close")

    def _cancel(self) -> None:
        self.worker.cancel()
        self.reject()

    def reject(self) -> None:
        self.worker.cancel()
        if self.worker.isRunning():
            self.worker.wait(3000)
        super().reject()


def sign_in_with_google(parent, client_id: str, client_secret: str = "",
                        scopes=None) -> dict | None:
    """Run the sign-in and return the tokens, or None when it did not finish."""
    client_id = (client_id or "").strip()
    if not client_id:
        QMessageBox.information(
            parent, "Google sign-in",
            "Add your Google client ID first.\n\n"
            "It comes from Google Cloud Console (OAuth client type: Desktop app) and "
            "looks like 123456-abc.apps.googleusercontent.com.")
        return None
    dialog = GoogleSignInDialog(parent, client_id, client_secret, scopes)
    dialog.exec()
    return dialog.tokens
