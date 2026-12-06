"""Step 1: personal or organisation workspace."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup

from app.ui.components import ChoiceCard

from .base import WizardStep, make_section


class WorkspaceStep(WizardStep):
    key = "workspace"
    nav_title = "Choose your workspace"
    nav_hint = "Personal or shared"
    title = "Choose your workspace"
    subtitle = "Start with a personal space or set up a shared organisation."

    def __init__(self):
        super().__init__()
        page, column = make_section(14)
        self.personal_button = ChoiceCard(
            "user", "Personal workspace",
            "A private space for your own projects and automations.", "personal")
        self.organization_button = ChoiceCard(
            "users", "Organisation workspace",
            "A shared place for your team, apps, and workflows.", "organization")
        self.group = QButtonGroup(page)
        self.group.setExclusive(True)
        for button in (self.personal_button, self.organization_button):
            self.group.addButton(button)
            column.addWidget(button)
        self.personal_button.setChecked(True)
        column.addStretch(1)
        self.add_section("Workspace", page)

    @property
    def kind(self) -> str:
        return "organization" if self.organization_button.isChecked() else "personal"

    def collect(self) -> dict:
        return {"kind": self.kind}
