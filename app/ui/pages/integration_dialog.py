"""Add / edit a custom integration.

The name is a plain text box. The only drop-down at the top is the *type* of
integration; choosing a type swaps in the form for that type, built from
``INTEGRATION_TYPES`` so each type shows only the settings it needs.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget,
)

from ..google_sign_in_dialog import sign_in_with_google
from ...services.google_sign_in import parse_scopes
from ..icons import available_node_icons, store_node_icon
from ...services.integrations import (
    DEFAULT_TYPE, INTEGRATION_TYPES, IntegrationError, clean_config,
    validate_integration, visible_fields,
)
from ..theme import theme
from ..widgets import IconButton, label, scrolled


class TypeForm(QWidget):
    """The configuration form for one integration type."""

    def __init__(self, type_name: str):
        super().__init__()
        self.type_name = type_name
        self.spec = INTEGRATION_TYPES[type_name]
        self.inputs: dict[str, QWidget] = {}
        self.buttons: dict[str, IconButton] = {}
        self._rows: dict[str, tuple[QLabel, QWidget]] = {}
        self._errors: dict[str, QLabel] = {}
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(10)
        self._form = form
        for f in self.spec.fields:
            if f.kind == "signin":
                button = IconButton("globe", f.label or "Sign in with Google", "primary", 14)
                button.clicked.connect(self._google_sign_in)
                form.addRow(button)
                self.buttons[f.key] = button
                continue
            if f.kind == "select":
                widget = QComboBox()
                widget.addItems(list(f.options))
                widget.currentIndexChanged.connect(self._update_visibility)
            elif f.kind == "multiline":
                widget = QPlainTextEdit()
                widget.setPlaceholderText(f.placeholder)
                widget.setMaximumHeight(84)
            else:
                widget = QLineEdit()
                widget.setPlaceholderText(f.placeholder)
                if f.kind == "password":
                    widget.setEchoMode(QLineEdit.EchoMode.Password)
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(widget)
            error = QLabel()
            error.setWordWrap(True)
            error.hide()
            column.addWidget(error)
            form.addRow(f.label, holder)
            self.inputs[f.key] = widget
            self._errors[f.key] = error
            self._rows[f.key] = (form.labelForField(holder), holder)
        self._update_visibility()

    # reading / writing
    def _read(self, key: str) -> str:
        widget = self.inputs[key]
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, QPlainTextEdit):
            return widget.toPlainText()
        return widget.text()

    def raw_values(self) -> dict:
        return {key: self._read(key) for key in self.inputs}

    def values(self) -> dict:
        return clean_config(self.type_name, self.raw_values())

    def set_values(self, values: dict) -> None:
        for key, widget in self.inputs.items():
            value = str(values.get(key, ""))
            if isinstance(widget, QComboBox):
                index = widget.findText(value)
                widget.setCurrentIndex(index if index >= 0 else 0)
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
            else:
                widget.setText(value)
        self._update_visibility()

    def _google_sign_in(self) -> None:
        """Sign in once, then fill the token fields, so nobody copies a token."""
        client_id = self._read("client_id") if "client_id" in self.inputs else ""
        secret = self._read("client_secret") if "client_secret" in self.inputs else ""
        scopes = parse_scopes(self._read("scopes")) if "scopes" in self.inputs else ()
        tokens = sign_in_with_google(self.window(), client_id, secret, scopes=scopes or None)
        if not tokens:
            return
        if "token" in self.inputs:
            self.inputs["token"].setText(tokens.get("access_token", ""))
        if "refresh_token" in self.inputs:
            self.inputs["refresh_token"].setText(tokens.get("refresh_token", ""))
        button = self.sender()
        if isinstance(button, IconButton):
            button.setText("Signed in with Google")

    # visibility and errors
    def _update_visibility(self) -> None:
        shown = {f.key for f in visible_fields(self.type_name, self.raw_values())}
        for key, (caption, holder) in self._rows.items():
            caption.setVisible(key in shown)
            holder.setVisible(key in shown)

    def show_errors(self, errors: dict[str, str]) -> None:
        for key, widget in self._errors.items():
            message = errors.get(key, "")
            widget.setText(message)
            widget.setStyleSheet(f"color: {theme['err']}; font-size: 12px;")
            widget.setVisible(bool(message))


class AddIntegrationDialog(QDialog):
    def __init__(self, parent=None, existing: dict | None = None, other_names=(),
                 initial_type: str | None = None, initial_name: str = "",
                 initial_values: dict | None = None):
        super().__init__(parent)
        self.existing = existing
        self.initial_values = dict(initial_values or {})
        self.other_names = list(other_names)
        self.result_data: dict | None = None
        self.delete_requested = False
        self.setWindowTitle("Edit integration" if existing else "Add custom integration")
        self.setMinimumSize(560, 640)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 22)
        root.setSpacing(12)
        root.addWidget(label(self.windowTitle(), "h1"))
        root.addWidget(label(
            "Name it, pick the type of integration, then fill in the settings for that type. "
            "Settings are stored in this app's local configuration.", "muted", True))

        top = QFormLayout()
        top.setVerticalSpacing(10)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Custom tool")
        self.name_error = QLabel()
        self.name_error.hide()
        name_holder = QWidget()
        name_col = QVBoxLayout(name_holder)
        name_col.setContentsMargins(0, 0, 0, 0)
        name_col.setSpacing(2)
        name_col.addWidget(self.name)
        name_col.addWidget(self.name_error)
        top.addRow("Name", name_holder)
        self.kind = QComboBox()
        for type_name in INTEGRATION_TYPES:
            self.kind.addItem(type_name, type_name)
        top.addRow("Integration type", self.kind)
        self.description = QLineEdit()
        self.description.setPlaceholderText("Optional: what does this connect to?")
        top.addRow("Description", self.description)
        self.icon_source = QComboBox()
        for text, value in (("Automatic", "automatic"), ("Choose from node icons", "existing"),
                            ("Upload image", "upload"), ("Image URL", "url")):
            self.icon_source.addItem(text, value)
        top.addRow("Icon source", self.icon_source)
        self.builtin_icon = QComboBox()
        for filename in available_node_icons():
            self.builtin_icon.addItem(filename, filename)
        top.addRow("Node icon", self.builtin_icon)
        self.icon_labels = {"Node icon": top.labelForField(self.builtin_icon)}
        self.icon_upload_row = QWidget()
        upload_layout = QHBoxLayout(self.icon_upload_row)
        upload_layout.setContentsMargins(0, 0, 0, 0)
        self.uploaded_icon_label = QLabel("No image selected")
        upload_layout.addWidget(self.uploaded_icon_label, 1)
        self.browse_icon = IconButton("folder", "Choose image…", "outline", 13)
        self.browse_icon.clicked.connect(self._browse_icon)
        upload_layout.addWidget(self.browse_icon)
        top.addRow("Image file", self.icon_upload_row)
        self.icon_labels["Image file"] = top.labelForField(self.icon_upload_row)
        self.icon_url = QLineEdit()
        self.icon_url.setPlaceholderText("https://example.com/icon.png")
        top.addRow("Image URL", self.icon_url)
        self.icon_labels["Image URL"] = top.labelForField(self.icon_url)
        self.icon_file_path: Path | None = None
        self.icon_source.currentIndexChanged.connect(self._update_icon_fields)
        root.addLayout(top)

        self.hint = label("", "muted", True)
        root.addWidget(self.hint)

        self.forms: dict[str, TypeForm] = {}
        self.stack = QStackedWidget()
        for type_name in INTEGRATION_TYPES:
            form = TypeForm(type_name)
            self.forms[type_name] = form
            self.stack.addWidget(form)
        holder = QWidget()
        holder_col = QVBoxLayout(holder)
        holder_col.setContentsMargins(0, 0, 8, 0)
        holder_col.addWidget(self.stack)
        holder_col.addStretch()
        root.addWidget(scrolled(holder), 1)

        buttons = QHBoxLayout()
        if existing:
            remove = IconButton("x", "Remove", "danger", 13)
            remove.clicked.connect(self._remove)
            buttons.addWidget(remove)
        buttons.addStretch()
        cancel = IconButton("", "Cancel", "outline", 13)
        cancel.clicked.connect(self.reject)
        self.save_button = IconButton("check", "Save changes" if existing else "Add integration",
                                      "primary", 13)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.save_button)
        root.addLayout(buttons)

        self.kind.currentIndexChanged.connect(self._type_changed)
        if existing:
            self.name.setText(existing["name"])
            self.description.setText(existing.get("description", ""))
            index = self.kind.findData(existing["type"])
            self.kind.setCurrentIndex(index if index >= 0 else 0)
            self.forms[self.current_type()].set_values(existing.get("config", {}))
        else:
            if initial_name:
                self.name.setText(initial_name)
            self.kind.setCurrentIndex(max(0, self.kind.findData(initial_type or DEFAULT_TYPE)))
            if self.initial_values:
                self.forms[self.current_type()].set_values(self.initial_values)
        if existing and existing.get("icon"):
            icon_index = self.builtin_icon.findData(existing["icon"])
            if icon_index >= 0:
                self.icon_source.setCurrentIndex(self.icon_source.findData("existing"))
                self.builtin_icon.setCurrentIndex(icon_index)
        self._type_changed()
        self._update_icon_fields()

    def _update_icon_fields(self) -> None:
        source = self.icon_source.currentData()
        self.builtin_icon.setVisible(source == "existing")
        self.icon_upload_row.setVisible(source == "upload")
        self.icon_url.setVisible(source == "url")
        for key, widget in self.icon_labels.items():
            widget.setVisible(
                (key == "Node icon" and source == "existing")
                or (key == "Image file" and source == "upload")
                or (key == "Image URL" and source == "url")
            )

    def _browse_icon(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose integration icon", "",
            "Image files (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not filename:
            return
        self.icon_file_path = Path(filename)
        self.uploaded_icon_label.setText(self.icon_file_path.name)

    def _selected_icon(self) -> str:
        source = self.icon_source.currentData()
        if source == "existing":
            return self.builtin_icon.currentData() or ""
        if source == "upload":
            if self.icon_file_path is None:
                raise ValueError("Choose an image file for the integration icon.")
            if self.icon_file_path.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("Choose an image no larger than 5 MB.")
            return store_node_icon(self.icon_file_path.read_bytes(), self.icon_file_path.name)
        if source == "url":
            url = self.icon_url.text().strip()
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.netloc:
                raise ValueError("Enter a full HTTPS URL for the icon.")
            request = Request(url, headers={"User-Agent": "OfficeMind"})
            with urlopen(request, timeout=10) as response:
                if urlsplit(response.geturl()).scheme != "https":
                    raise ValueError("The icon link must remain on HTTPS.")
                data = response.read(5 * 1024 * 1024 + 1)
            return store_node_icon(data, Path(parts.path).name or "linked_icon")
        return ""

    def current_type(self) -> str:
        return self.kind.currentData()

    def current_form(self) -> TypeForm:
        return self.forms[self.current_type()]

    def _type_changed(self) -> None:
        self.stack.setCurrentWidget(self.current_form())
        self.hint.setText(INTEGRATION_TYPES[self.current_type()].hint)

    def _remove(self) -> None:
        self.delete_requested = True
        self.accept()

    def _save(self) -> None:
        type_name = self.current_type()
        form = self.current_form()
        name = self.name.text()
        errors = validate_integration(type_name, name, form.raw_values(), self.other_names)
        self.name_error.setText(errors.get("name", ""))
        self.name_error.setStyleSheet(f"color: {theme['err']}; font-size: 12px;")
        self.name_error.setVisible("name" in errors)
        form.show_errors(errors)
        if errors:
            return
        try:
            icon = self._selected_icon()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Icon not saved", str(exc))
            return
        self.result_data = {"name": name.strip(), "type": type_name,
                            "description": self.description.text().strip(),
                            "config": form.values(), "icon": icon}
        self.accept()


def add_integration_flow(parent, hub, initial_type: str | None = None,
                         initial_name: str = "", initial_values: dict | None = None) -> dict | None:
    """Open the add dialog and save the result. Returns the new record or None."""
    names = [r["name"] for r in hub.custom_items()]
    dialog = AddIntegrationDialog(parent, other_names=names, initial_type=initial_type,
                                  initial_name=initial_name, initial_values=initial_values)
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_data:
        return None
    data = dialog.result_data
    try:
        return hub.add_custom(
            data["name"], data["type"], data["description"], data["config"],
            data.get("icon", ""))
    except IntegrationError as exc:
        QMessageBox.warning(parent, "Integration not saved", "\n".join(exc.errors.values()))
        return None


def edit_integration_flow(parent, hub, integration_id: str) -> None:
    """Edit or remove one custom integration."""
    record = hub.store.get(integration_id)
    if not record:
        return
    names = [r["name"] for r in hub.custom_items() if r["id"] != integration_id]
    dialog = AddIntegrationDialog(parent, existing=record, other_names=names)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    if dialog.delete_requested:
        answer = QMessageBox.question(
            parent, "Remove integration",
            f"Remove {record['name']}? Workflow steps that use it are removed too.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            hub.remove_custom(integration_id)
        return
    data = dialog.result_data
    if not data:
        return
    try:
        hub.update_custom(integration_id, data["name"], data["type"],
                          data["description"], data["config"], data.get("icon", ""))
    except IntegrationError as exc:
        QMessageBox.warning(parent, "Changes not saved", "\n".join(exc.errors.values()))
