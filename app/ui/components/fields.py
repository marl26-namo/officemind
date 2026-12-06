"""Form fields: icon + input (with show/hide for passwords) and select boxes."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from app.ui.widgets import IconButton, IconLabel, label, repolish


class FormField(QWidget):
    """A captioned single-line input. ``input`` is the underlying QLineEdit."""

    def __init__(self, caption: str, placeholder: str = "", icon_name: str = "",
                 password: bool = False, name: str = ""):
        super().__init__()
        if name:
            self.setObjectName(name)
        self._focused = False
        self._invalid = False

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(7)
        self.caption = label(caption, "fieldLabel")
        column.addWidget(self.caption)

        self.frame = QFrame()
        self.frame.setObjectName("Field")
        self.frame.setProperty("state", "normal")
        self.frame.setMinimumHeight(46)
        row = QHBoxLayout(self.frame)
        row.setContentsMargins(14, 0, 8, 0)
        row.setSpacing(10)

        if icon_name:
            self.icon = IconLabel(icon_name, 17, "text3")
            row.addWidget(self.icon)

        self.input = QLineEdit()
        self.input.setObjectName("Bare")
        self.input.setPlaceholderText(placeholder)
        self.input.installEventFilter(self)
        self.input.textChanged.connect(lambda _text: self.set_invalid(False))
        row.addWidget(self.input, 1)

        self.reveal = None
        if password:
            self.input.setEchoMode(QLineEdit.EchoMode.Password)
            self.reveal = IconButton("eye", "", "icon", 16, "Show / hide password")
            self.reveal.setCheckable(True)
            self.reveal.setFixedSize(32, 32)
            self.reveal.toggled.connect(self._toggle_reveal)
            row.addWidget(self.reveal)
        column.addWidget(self.frame)

    # -- api -------------------------------------------------------------
    def text(self) -> str:
        return self.input.text()

    def setFocus(self, *args):  # noqa: N802 - mirror Qt naming
        self.input.setFocus(*args)

    def set_caption(self, text: str) -> None:
        self.caption.setText(text)

    def set_placeholder(self, text: str) -> None:
        self.input.setPlaceholderText(text)

    def set_invalid(self, invalid: bool) -> None:
        if invalid != self._invalid:
            self._invalid = invalid
            self._refresh()

    # -- internals -------------------------------------------------------
    def _toggle_reveal(self, shown: bool) -> None:
        self.input.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)
        self.reveal.icon_name = "eye-off" if shown else "eye"
        self.reveal.refresh_theme()

    def _refresh(self) -> None:
        state = "invalid" if self._invalid else "focus" if self._focused else "normal"
        self.frame.setProperty("state", state)
        repolish(self.frame)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        if obj is self.input:
            if event.type() == QEvent.Type.FocusIn:
                self._focused = True
                self._refresh()
            elif event.type() == QEvent.Type.FocusOut:
                self._focused = False
                self._refresh()
        return super().eventFilter(obj, event)


class SelectField(QWidget):
    """A captioned drop-down. ``combo`` is the underlying QComboBox."""

    def __init__(self, caption: str, items: list[str], name: str = ""):
        super().__init__()
        if name:
            self.setObjectName(name)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(7)
        self.caption = label(caption, "fieldLabel")
        self.combo = QComboBox()
        self.combo.setObjectName("FieldCombo")
        self.combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.combo.addItems(items)
        column.addWidget(self.caption)
        column.addWidget(self.combo)

    def text(self) -> str:
        return self.combo.currentText()

    def set_text(self, value: str) -> None:
        index = self.combo.findText(value)
        if index >= 0:
            self.combo.setCurrentIndex(index)
