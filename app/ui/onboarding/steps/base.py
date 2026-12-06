"""Base class for onboarding wizard steps."""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget


def make_section(spacing: int = 16) -> tuple[QWidget, QVBoxLayout]:
    """A blank, top-aligned content page for a step (or a tab within a step)."""
    page = QWidget()
    column = QVBoxLayout(page)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(spacing)
    return page, column


class WizardStep:
    """One stage of the setup wizard.

    A step shows in the left stepper (``nav_title`` / ``nav_hint``) and owns one or
    more *sections*; when it has several, the card shows them as tabs.
    """

    key = ""
    nav_title = ""
    nav_hint = ""
    title = ""
    subtitle = ""

    def __init__(self):
        self._sections: dict[str, QWidget] = {}

    def add_section(self, name: str, widget: QWidget) -> None:
        self._sections[name] = widget

    def section_names(self) -> list[str]:
        return list(self._sections)

    def section_widget(self, name: str) -> QWidget:
        return self._sections[name]

    def all_widgets(self) -> list[QWidget]:
        return list(self._sections.values())

    def on_enter(self, data: dict) -> None:
        """Called when the step is shown; ``data`` holds earlier steps' answers."""

    def validate(self, section: str) -> str | None:
        """Return an error message if ``section`` is incomplete, else None."""
        return None

    def collect(self) -> dict:
        """This step's answers, merged into the final result."""
        return {}
