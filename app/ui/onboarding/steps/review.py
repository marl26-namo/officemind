"""Step 5: review the answers before launching the workspace."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from pathlib import Path

from app.data.integrations import CATALOG
from app.services.workspace import Workspace, WorkspaceError
from app.ui.widgets import divider, label

from .base import WizardStep, make_section


class ReviewStep(WizardStep):
    key = "review"
    nav_title = "Review and launch"
    nav_hint = "Check everything"
    title = "Everything look right?"
    subtitle = "Review your choices, then create and launch your workspace."
    finish_label = "Launch workspace"

    def __init__(self):
        super().__init__()
        page, column = make_section(12)
        self.summary = QFrame()
        self.summary.setObjectName("SummaryBox")
        self.rows = QVBoxLayout(self.summary)
        self.rows.setContentsMargins(18, 8, 18, 8)
        self.rows.setSpacing(0)
        column.addWidget(self.summary)
        self.note = label("", "caption", True)
        column.addWidget(self.note)
        column.addStretch(1)
        self.add_section("Review", page)

    def on_enter(self, data: dict) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        organization = data.get("kind") == "organization"
        apps = [CATALOG[k].name for k in data.get("apps", []) if k in CATALOG]
        region = ", ".join(v for v in (data.get("country"), data.get("timezone"),
                                       data.get("currency")) if v)
        industry = data.get("industry", "")
        try:
            folder = str(Workspace.folder_for(Path(data.get("root", "")), data.get("name", "")))
        except WorkspaceError:
            folder = ""
        self.note.setText("Launching creates this folder, encrypted with your workspace password. "
                          "Back it up from Settings, Workspace & Backup.")
        entries = [
            ("Workspace", "Organisation" if organization else "Personal"),
            ("Name", data.get("name", "")),
            ("Folder", folder),
            ("Security", "Encrypted with your workspace password"),
            ("Industry", "" if industry.startswith("Select") else industry),
            ("Team", f"{data.get('team_size', '')}, {len(data.get('invites', []))} invited"
             if organization else ""),
            ("Region", region),
            ("Apps", ", ".join(apps) if apps else "None yet"),
            ("AI model", data.get("ai_provider_name", "")),
        ]
        entries = [(k, v) for k, v in entries if v]
        for index, (key, value) in enumerate(entries):
            row = QFrame()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 11, 0, 11)
            line.setSpacing(16)
            heading = label(key, "muted")
            heading.setMinimumWidth(90)
            line.addWidget(heading)
            line.addWidget(label(value, "h3", True), 1)
            self.rows.addWidget(row)
            if index < len(entries) - 1:
                self.rows.addWidget(divider())
