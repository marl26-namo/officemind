"""Step 2: workspace name, team and region (shown as tabs)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimeZone, Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QWidget

from app.services.workspace import Workspace, WorkspaceError, password_problem
from app.ui.auth.validation import is_valid_email, password_score
from app.ui.components import FormField, SelectField, StrengthMeter, link_button
from app.ui.widgets import label
from app.ui.workspace_dialogs import set_workspace_root, workspace_root

from .base import WizardStep, make_section

INDUSTRIES = ["Select an industry", "Professional services", "Finance", "Technology",
              "Healthcare", "Education", "Other"]
TEAM_SIZES = ["Just me", "2-10 people", "11-50 people", "51+ people"]
COUNTRIES = ["Select a country", "Malawi", "South Africa", "Kenya", "Nigeria", "Ghana",
             "Tanzania", "Zambia", "Zimbabwe", "United Kingdom", "United States", "Canada",
             "Germany", "India", "Australia", "Other"]
TIME_ZONES = ["UTC", "Africa/Blantyre", "Africa/Johannesburg", "Africa/Lagos", "Africa/Nairobi",
              "Europe/London", "Europe/Berlin", "America/New_York", "America/Los_Angeles",
              "Asia/Dubai", "Asia/Kolkata", "Asia/Singapore", "Australia/Sydney"]
CURRENCIES = ["Select a currency", "USD", "EUR", "GBP", "MWK", "ZAR", "KES", "NGN", "GHS",
              "TZS", "ZMW", "INR", "AUD", "CAD"]


def _system_time_zone() -> str:
    try:
        return bytes(QTimeZone.systemTimeZoneId()).decode()
    except Exception:  # pragma: no cover - platform dependent
        return ""


class _Requests(QObject):
    """Lets the name page ask the window to open or restore an existing workspace."""

    open_existing = Signal()
    restore_backup = Signal()


class DetailsStep(WizardStep):
    key = "details"
    nav_title = "Set up your details"
    nav_hint = "Name, password and region"
    title = "Tell us about your workspace"
    subtitle = "A few details help us tailor OfficeMind to you."

    def __init__(self, user_name: str = ""):
        super().__init__()
        self.user_name = user_name
        self.kind = "personal"
        self.requests = _Requests()
        self.root = workspace_root()

        # General
        general, column = make_section()
        self.name = FormField("Workspace name", "", "folder", name="WorkspaceName")
        self.industry = SelectField("Industry", INDUSTRIES, name="OrganizationIndustry")
        column.addWidget(self.name)
        self.location = label("", "caption", True)
        column.addWidget(self.location)
        where = QHBoxLayout()
        where.setSpacing(16)
        change = link_button("Change location…")
        change.clicked.connect(self._choose_location)
        existing = link_button("Open an existing workspace")
        existing.clicked.connect(lambda _=False: self.requests.open_existing.emit())
        restore = link_button("Restore from a backup")
        restore.clicked.connect(lambda _=False: self.requests.restore_backup.emit())
        for button in (change, existing, restore):
            where.addWidget(button)
        where.addStretch(1)
        links = QWidget()
        links.setLayout(where)
        column.addWidget(links)
        column.addWidget(self.industry)
        column.addStretch(1)
        self.name.input.textChanged.connect(lambda _t: self._update_location())
        self.add_section("General", general)

        # Security
        security, column = make_section()
        column.addWidget(label(
            "This password encrypts your workflows, connections and records. It is needed to "
            "open the workspace and to restore a backup. It cannot be recovered if it is lost.",
            "caption", True))
        self.password = FormField("Workspace password", "At least 8 characters", "key",
                                  password=True, name="WorkspacePassword")
        self.meter = StrengthMeter()
        self.password.input.textChanged.connect(lambda t: self.meter.set_score(password_score(t)))
        self.confirm = FormField("Confirm password", "", "key", password=True,
                                 name="WorkspacePasswordConfirm")
        column.addWidget(self.password)
        column.addWidget(self.meter)
        column.addWidget(self.confirm)
        column.addStretch(1)
        self._security_section = security
        self._update_location()

        # Team
        team, column = make_section()
        self.team_size = SelectField("Team size", TEAM_SIZES, name="OrganizationTeamSize")
        self.invites_field = FormField("Invite teammates (optional)", "teammate@company.com, ...",
                                       "mail", name="OrganizationInvites")
        self.invites = self.invites_field.input
        column.addWidget(self.team_size)
        column.addWidget(self.invites_field)
        column.addStretch(1)
        self._team_section = team

        # Region
        region, column = make_section()
        self.country = SelectField("Country", COUNTRIES, name="Country")
        zones = list(TIME_ZONES)
        system_zone = _system_time_zone()
        if system_zone and system_zone not in zones:
            zones.insert(0, system_zone)
        self.time_zone = SelectField("Time zone", zones, name="TimeZone")
        self.time_zone.set_text(system_zone)
        self.currency = SelectField("Currency", CURRENCIES, name="Currency")
        for field in (self.country, self.time_zone, self.currency):
            column.addWidget(field)
        column.addStretch(1)
        self._region_section = region
        self.add_section("Region", region)
        self._apply_kind()

    # -- workspace folder -------------------------------------------------------
    def folder(self) -> Path | None:
        try:
            return Workspace.folder_for(self.root, self.name.text())
        except WorkspaceError:
            return None

    def _update_location(self) -> None:
        folder = self.folder()
        self.location.setText(f"Saved in: {folder}" if folder else f"Saved in: {self.root}")

    def _choose_location(self) -> None:
        chosen = QFileDialog.getExistingDirectory(None, "Where should workspaces be saved?",
                                                  str(self.root if self.root.exists() else Path.home()))
        if chosen:
            self.root = Path(chosen)
            set_workspace_root(self.root)
            self._update_location()

    # -- dynamic sections -------------------------------------------------------
    def _apply_kind(self) -> None:
        """Organisations get a Team tab; personal workspaces skip it."""
        general, region = self._sections["General"], self._sections["Region"]
        sections = {"General": general, "Security": self._security_section}
        if self.kind == "organization":
            sections["Team"] = self._team_section
        sections["Region"] = region
        self._sections = sections

    def all_widgets(self) -> list:
        # Include Team even while hidden so the wizard's stack owns the widget.
        widgets = list(self._sections.values())
        for hidden in (self._team_section, self._security_section):
            if hidden not in widgets:
                widgets.append(hidden)
        return widgets

    def on_enter(self, data: dict) -> None:
        self.kind = data.get("kind", "personal")
        self._apply_kind()
        if self.kind == "organization":
            self.name.set_caption("Organisation name")
            self.name.set_placeholder("e.g. Northstar Studio")
            self.subtitle = "Add a few details to personalise your shared workspace."
        else:
            self.name.set_caption("Workspace name")
            self.name.set_placeholder("My workspace")
            if not self.name.text().strip() and self.user_name:
                self.name.input.setText(f"{self.user_name}'s workspace")
            self.subtitle = "Name your personal space and choose your region."

    # -- validation -------------------------------------------------------------
    def _invite_list(self) -> list[str]:
        return [a.strip() for a in self.invites.text().split(",") if a.strip()]

    def validate(self, section: str) -> str | None:
        if section == "General" and not self.name.text().strip():
            self.name.set_invalid(True)
            self.name.setFocus()
            return ("Enter an organisation name." if self.kind == "organization"
                    else "Enter a workspace name.")
        if section == "General":
            folder = self.folder()
            if folder is None:
                self.name.set_invalid(True)
                return "Use letters or numbers in the name."
            if Workspace.exists(self.root, self.name.text()):
                self.name.set_invalid(True)
                return (f"A workspace named “{folder.name}” already exists in {self.root}. "
                        "Open it, restore a backup, or choose another name.")
            if folder.exists() and any(folder.iterdir()):
                self.name.set_invalid(True)
                return f"The folder “{folder.name}” already exists and is not empty. Choose another name."
        if section == "Security":
            problem = password_problem(self.password.text())
            if problem:
                self.password.set_invalid(True)
                self.password.setFocus()
                return problem
            if self.password.text() != self.confirm.text():
                self.confirm.set_invalid(True)
                self.confirm.setFocus()
                return "The two passwords do not match."
        if section == "Team":
            invalid = [a for a in self._invite_list() if not is_valid_email(a)]
            if invalid:
                self.invites_field.set_invalid(True)
                self.invites_field.setFocus()
                return f"Check this email address: {invalid[0]}"
        return None

    def collect(self) -> dict:
        organization = self.kind == "organization"
        country, currency = self.country.text(), self.currency.text()
        return {
            "name": self.name.text().strip(),
            "root": str(self.root),
            "workspace_password": self.password.text(),
            "industry": self.industry.text(),
            "team_size": self.team_size.text() if organization else "Just me",
            "invites": self._invite_list() if organization else [],
            "country": "" if country.startswith("Select") else country,
            "timezone": self.time_zone.text(),
            "currency": "" if currency.startswith("Select") else currency,
        }
