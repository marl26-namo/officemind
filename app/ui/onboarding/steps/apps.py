"""Step 3: choose the apps to connect first."""
from __future__ import annotations

from PySide6.QtWidgets import QGridLayout

from app.data.integrations import CATALOG
from app.ui.components import AppTile
from app.ui.widgets import label

from .base import WizardStep, make_section

SUGGESTED_APPS = ["tnm_mpamba", "airtel_money", "national_bank_mw", "fdh_bank",
                  "postgresql", "mysql", "supabase", "http_api", "whatsapp", "sms", "slack", "openai"]
COLUMNS = 3


class AppsStep(WizardStep):
    key = "apps"
    nav_title = "Connect your apps"
    nav_hint = "Payments, databases and APIs"
    title = "Connect your services"
    subtitle = "Choose mobile money, banking, databases and API services. Google ecosystem tools are installed as plugins."

    def __init__(self):
        super().__init__()
        page, column = make_section(14)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.tiles: dict[str, AppTile] = {}
        for index, key in enumerate(SUGGESTED_APPS):
            item = CATALOG.get(key)
            if item is None:
                continue
            tile = AppTile(key, item.name)
            self.tiles[key] = tile
            grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
        for col in range(COLUMNS):
            grid.setColumnStretch(col, 1)
        column.addLayout(grid)
        column.addWidget(label("Optional. Skipping this step is fine.", "caption"))
        column.addStretch(1)
        self.add_section("Apps", page)

    def selected(self) -> list[str]:
        return [key for key, tile in self.tiles.items() if tile.isChecked()]

    def collect(self) -> dict:
        return {"apps": self.selected()}
