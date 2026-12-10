"""The setup wizard: stepper sidebar on the left, tabbed card on the right."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QProgressBar, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from app.ui.theme import theme
from app.ui.widgets import FadeStackedWidget, IconButton, divider, label

from .sidebar import StepperSidebar
from .steps import build_steps

APPROX_MINUTES = 2


class _Backdrop(QWidget):
    """Window background with soft brand-coloured arcs, like the reference design."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme["bg"]))
        p.setPen(Qt.PenStyle.NoPen)
        tint = QColor(theme["accent"])
        tint.setAlpha(24)
        p.setBrush(tint)
        w, h = self.width(), self.height()
        p.drawEllipse(w - 300, -200, 560, 560)
        p.drawEllipse(-160, h - 220, 360, 360)


class SetupWizard(QWidget):
    completed = Signal(dict)
    exit_requested = Signal()
    open_workspace_requested = Signal()
    restore_requested = Signal()

    def __init__(self, user_name: str = "", user_email: str = ""):
        super().__init__()
        self.user_name = user_name
        self.user_email = user_email
        self.steps = build_steps(user_name)
        for step in self.steps:
            requests = getattr(step, "requests", None)
            if requests is not None:
                requests.open_existing.connect(self.open_workspace_requested)
                requests.restore_backup.connect(self.restore_requested)
        self.step_index = 0
        self.section_index = 0
        self._reached = {i: 0 for i in range(len(self.steps))}

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = StepperSidebar([(s.nav_title, s.nav_hint) for s in self.steps])
        self.sidebar.setFixedWidth(320)
        self.sidebar.step_clicked.connect(self.go_to_step)
        root.addWidget(self.sidebar)

        backdrop = _Backdrop()
        outer = QVBoxLayout(backdrop)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        holder = QWidget()
        holder_column = QVBoxLayout(holder)
        holder_column.setContentsMargins(36, 28, 36, 28)
        holder_column.addStretch(1)
        holder_row = QHBoxLayout()
        holder_row.addStretch(1)
        holder_row.addWidget(self._build_card(), 100)
        holder_row.addStretch(1)
        holder_column.addLayout(holder_row)
        holder_column.addStretch(1)
        scroll.setWidget(holder)
        outer.addWidget(scroll)
        root.addWidget(backdrop, 1)

        self._enter_step(0)
        self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sidebar.setVisible(self.width() >= 900)

    # -- construction -----------------------------------------------------------
    def _build_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("WizardCard")
        card.setMaximumWidth(780)
        column = QVBoxLayout(card)
        column.setContentsMargins(38, 28, 38, 26)
        column.setSpacing(0)

        head = QHBoxLayout()
        self.counter = label("", "authEyebrow")
        head.addWidget(self.counter)
        head.addStretch()
        head.addWidget(label(f"Approx. time: {APPROX_MINUTES} mins", "caption"))
        column.addLayout(head)
        column.addSpacing(10)
        self.title = label("", "title", True)
        self.subtitle = label("", "subtitle", True)
        column.addWidget(self.title)
        column.addSpacing(4)
        column.addWidget(self.subtitle)
        column.addSpacing(14)

        self.tabs_bar = QWidget()
        self.tabs_row = QHBoxLayout(self.tabs_bar)
        self.tabs_row.setContentsMargins(0, 0, 0, 0)
        self.tabs_row.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        column.addWidget(self.tabs_bar)
        self.tabs_divider = divider()
        column.addWidget(self.tabs_divider)
        column.addSpacing(22)

        self.stack = FadeStackedWidget()
        for step in self.steps:
            for widget in step.all_widgets():
                self.stack.addWidget(widget)
        column.addWidget(self.stack, 1)

        self.message = label("", "error", True)
        self.message.hide()
        column.addSpacing(8)
        column.addWidget(self.message)
        column.addSpacing(16)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(170)
        self.percent = label("", "caption")
        footer.addWidget(self.progress)
        footer.addWidget(self.percent)
        footer.addStretch()
        self.back_button = IconButton("arrow-left", "Previous", "outline", 15)
        self.back_button.setMinimumHeight(40)
        self.back_button.clicked.connect(self.previous)
        self.next_button = IconButton("arrow-right", "Next", "primary", 15)
        self.next_button.setMinimumHeight(40)
        self.next_button.setMinimumWidth(120)
        self.next_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.next_button.clicked.connect(self.next)
        footer.addWidget(self.back_button)
        footer.addWidget(self.next_button)
        column.addLayout(footer)
        return card

    # -- state ------------------------------------------------------------------
    @property
    def current_step(self):
        return self.steps[self.step_index]

    @property
    def current_step_key(self) -> str:
        return self.current_step.key

    @property
    def current_section(self) -> str:
        return self.current_step.section_names()[self.section_index]

    def data(self, upto: int | None = None) -> dict:
        """Merged answers of the first ``upto`` steps (all when omitted)."""
        merged: dict = {}
        for step in self.steps[:upto]:
            merged.update(step.collect())
        return merged

    def result(self) -> dict:
        details = self.data()
        details["user_name"] = self.user_name
        details["user_email"] = self.user_email
        return details

    def _enter_step(self, index: int) -> None:
        self.step_index = index
        self.section_index = 0
        self.steps[index].on_enter(self.data(index))

    def _page_position(self) -> tuple[int, int]:
        before = sum(len(s.section_names()) for s in self.steps[:self.step_index])
        total = sum(len(s.section_names()) for s in self.steps)
        return before + self.section_index, total

    # -- navigation -------------------------------------------------------------
    def next(self) -> None:
        step = self.current_step
        error = step.validate(self.current_section)
        if error:
            self._show_error(error)
            return
        self.message.hide()
        if self.section_index < len(step.section_names()) - 1:
            self.section_index += 1
            self._reached[self.step_index] = max(self._reached[self.step_index], self.section_index)
        elif self.step_index < len(self.steps) - 1:
            self._enter_step(self.step_index + 1)
        else:
            self.completed.emit(self.result())
            return
        self._refresh()

    def previous(self) -> None:
        self.message.hide()
        if self.section_index > 0:
            self.section_index -= 1
        elif self.step_index > 0:
            self._enter_step(self.step_index - 1)
            self.section_index = len(self.current_step.section_names()) - 1
        else:
            self.exit_requested.emit()
            return
        self._refresh()

    def go_to_step(self, index: int) -> None:
        if 0 <= index < self.step_index:
            self.message.hide()
            self._enter_step(index)
            self._refresh()

    def go_to_section(self, index: int) -> None:
        if 0 <= index <= self._reached[self.step_index]:
            self.message.hide()
            self.section_index = index
            self._refresh()

    def _show_error(self, text: str) -> None:
        self.message.setText(text)
        self.message.show()

    # -- view -------------------------------------------------------------------
    def _rebuild_tabs(self) -> None:
        while self.tabs_row.count():
            item = self.tabs_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                self.tab_group.removeButton(widget)
                widget.deleteLater()
        self.tab_buttons = []
        names = self.current_step.section_names()
        for index, name in enumerate(names):
            button = QPushButton(name)
            button.setObjectName("WizardTab")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setEnabled(index <= self._reached[self.step_index])
            button.clicked.connect(lambda _=False, i=index: self.go_to_section(i))
            self.tab_group.addButton(button)
            self.tabs_row.addWidget(button)
            self.tab_buttons.append(button)
        self.tabs_row.addStretch(1)
        multiple = len(names) > 1
        self.tabs_bar.setVisible(multiple)
        self.tabs_divider.setVisible(multiple)

    def _refresh(self) -> None:
        step = self.current_step
        self.sidebar.set_current(self.step_index)
        self.counter.setText(f"STEP {self.step_index + 1} OF {len(self.steps)}")
        self.title.setText(step.title)
        self.subtitle.setText(step.subtitle)
        self._rebuild_tabs()
        if self.tab_buttons:
            self.tab_buttons[self.section_index].setChecked(True)
        self.stack.setCurrentWidget(step.section_widget(self.current_section))

        position, total = self._page_position()
        percent = round(position / total * 100)
        self.progress.setValue(percent)
        self.percent.setText(f"{percent}% complete")

        last = self.step_index == len(self.steps) - 1 and \
            self.section_index == len(step.section_names()) - 1
        self.next_button.setText(getattr(step, "finish_label", "Next") if last else "Next")
        self.next_button.icon_name = "tick" if last else "arrow-right"
        self.next_button.refresh_theme()
