"""Step 2: workspace name, team and region (shown as tabs)."""
from __future__ import annotations

from PySide6.QtCore import QTimeZone

from app.ui.auth.validation import is_valid_email
from app.ui.components import FormField, SelectField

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


class DetailsStep(WizardStep):
    key = "details"
    nav_title = "Set up your details"
    nav_hint = "Name, team and region"
    title = "Tell us about your workspace"
    subtitle = "A few details help us tailor OfficeMind to you."

    def __init__(self, user_name: str = ""):
        super().__init__()
        self.user_name = user_name
        self.kind = "personal"

        # General
        general, column = make_section()
        self.name = FormField("Workspace name", "", "folder", name="WorkspaceName")
        self.industry = SelectField("Industry", INDUSTRIES, name="OrganizationIndustry")
        column.addWidget(self.name)
        column.addWidget(self.industry)
        column.addStretch(1)
        self.add_section("General", general)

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

    # -- dynamic sections -------------------------------------------------------
    def _apply_kind(self) -> None:
        """Organisations get a Team tab; personal workspaces skip it."""
        sections = {"General": self._sections["General"], "Region": self._sections["Region"]}
        if self.kind == "organization":
            sections = {"General": sections["General"], "Team": self._team_section,
                        "Region": sections["Region"]}
        self._sections = sections

    def all_widgets(self) -> list:
        # Include Team even while hidden so the wizard's stack owns the widget.
        widgets = list(self._sections.values())
        if self._team_section not in widgets:
            widgets.append(self._team_section)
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
            "industry": self.industry.text(),
            "team_size": self.team_size.text() if organization else "Just me",
            "invites": self._invite_list() if organization else [],
            "country": "" if country.startswith("Select") else country,
            "timezone": self.time_zone.text(),
            "currency": "" if currency.startswith("Select") else currency,
        }
