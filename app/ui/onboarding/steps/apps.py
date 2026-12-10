"""Step 3: integrations are custom, so there is nothing to pre-select."""
from __future__ import annotations

from app.ui.widgets import label

from .base import WizardStep, make_section


class AppsStep(WizardStep):
    key = "apps"
    nav_title = "Your integrations"
    nav_hint = "Added by you, later"
    title = "Integrations start empty"
    subtitle = ("Nothing is pre-configured. After launch, open Integrations and add whatever you "
                "use: any REST API, mobile money, bank, database, messaging service "
                "(WhatsApp, SMS, Telegram), MCP server or custom system.")

    def __init__(self):
        super().__init__()
        page, column = make_section(14)
        column.addWidget(label(
            "Every integration is a form you fill in: address, sign-in details and any extra "
            "settings your provider needs. Nothing here is required to continue.", "caption", True))
        column.addStretch(1)
        self.add_section("Integrations", page)

    def selected(self) -> list[str]:
        return []

    def collect(self) -> dict:
        return {"apps": []}
