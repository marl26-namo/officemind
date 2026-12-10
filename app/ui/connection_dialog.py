"""Create, edit or delete one saved connection (central credentials)."""
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from .pages.integration_dialog import TypeForm
from .widgets import label


class ConnectionDialog(QDialog):
    def __init__(self, store, type_name: str, parent=None, existing: dict | None = None,
                 default_name: str = "", preset: dict | None = None):
        super().__init__(parent)
        self.store, self.type_name, self.existing = store, type_name, existing
        self.saved: dict | None = None
        self.deleted = False
        self.setWindowTitle("Edit connection" if existing else "New connection")
        self.setMinimumWidth(460)
        col = QVBoxLayout(self)
        col.setSpacing(10)
        col.addWidget(label(f"{type_name} connection", "h2"))
        col.addWidget(label("Saved once, encrypted, and shared by every workflow that picks it. "
                            "Change a key here and all of them use the new one.", "caption", True))
        self.name = QLineEdit((existing or {}).get("name", default_name))
        self.name.setPlaceholderText("Name, e.g. My provider (Live)")
        col.addWidget(self.name)
        self.error = label("", "caption", True)
        self.error.setStyleSheet("color: #dc2626;")
        self.form = TypeForm(type_name)
        self.form.set_values((existing or {}).get("values") or preset or {})
        col.addWidget(self.form)
        col.addWidget(self.error)
        row = QHBoxLayout()
        if existing:
            delete = QPushButton("Delete")
            delete.clicked.connect(self._delete)
            row.addWidget(delete)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        col.addLayout(row)

    def _save(self) -> None:
        values = self.form.raw_values()
        errors = self.store.validate(self.name.text(), self.type_name, values, (self.existing or {}).get("id", ""))
        self.form.show_errors({k: v for k, v in errors.items() if k != "name"})
        if errors:
            self.error.setText(errors.get("name", "Check the highlighted fields."))
            return
        self.saved = self.store.save(self.name.text(), self.type_name, values, (self.existing or {}).get("id", ""))
        self.accept()

    def _delete(self) -> None:
        used = self.store.usage(self.existing["id"])
        text = f"Delete “{self.existing['name']}”?"
        if used:
            text += "\n\nThese workflows use it and will need another connection:\n• " + "\n• ".join(used[:8])
        if QMessageBox.question(self, "Delete connection", text) == QMessageBox.StandardButton.Yes:
            self.store.remove(self.existing["id"])
            self.deleted = True
            self.accept()
