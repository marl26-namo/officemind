"""The standard shape of an integration and its actions.

An integration is one small, independent class. It declares its actions and their
inputs, checks its credentials, signs in (and refreshes when needed), and runs one
action. The workflow engine only knows this interface, so a new integration is added
by writing one class and registering it. No change to the engine is needed.

Plain Python, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class IntegrationError(RuntimeError):
    """The integration cannot do the work. The message is safe to show a person."""


class CredentialError(IntegrationError):
    """The connection is missing or not complete."""


class ActionError(IntegrationError):
    """The action is unknown or its inputs are not complete."""


class AuthError(IntegrationError):
    """The service refused the sign-in."""


class ServiceError(IntegrationError):
    """The service answered with an error."""

    def __init__(self, message: str, status: int = 0, data=None):
        super().__init__(message)
        self.status = status
        self.data = data


class IntegrationTimeout(IntegrationError):
    """The service did not answer in time."""


@dataclass(frozen=True)
class InputField:
    """One input of an action, shown in the node's settings panel."""

    key: str
    label: str
    kind: str = "text"          # text | textarea | number | boolean | select | json
    required: bool = False
    default: Any = ""
    options: tuple = ()
    help: str = ""


@dataclass(frozen=True)
class ActionSpec:
    """One operation an integration can do."""

    key: str
    name: str
    description: str = ""
    inputs: tuple = ()
    save_as: str = "result"
    changes_data: bool = False      # a test may change data in the service


@dataclass
class IntegrationResult:
    """What the executor hands back to the workflow."""

    ok: bool
    integration: str
    action: str
    data: Any = None
    status: int = 0
    note: str = ""
    dry_run: bool = False

    def as_dict(self) -> dict:
        return {"ok": self.ok, "integration": self.integration, "action": self.action,
                "data": self.data, "status": self.status, "note": self.note,
                "dry_run": self.dry_run}


class Integration:
    """One service: Gmail, PostgreSQL, a REST API and so on."""

    key = ""
    name = ""
    description = ""
    category = "Apps"
    connection_type = ""        # the saved-connection form it uses (services.integrations)
    color = "#6b7280"
    glyph = "plug"

    # -- definition
    def actions(self) -> tuple:
        """Every action this integration offers (ActionSpec objects)."""
        return ()

    def action(self, key: str) -> ActionSpec | None:
        return next((a for a in self.actions() if a.key == str(key)), None)

    def credential_keys(self) -> tuple:
        """Credential names this integration needs. Used for clear checks."""
        return ()

    # -- sign-in
    def validate_credentials(self, credentials: dict) -> list[str]:
        """Missing or wrong connection settings. Empty when the connection is ready."""
        values = credentials or {}
        return [f"Choose a connection with {name}." for name in self.credential_keys()
                if not str(values.get(name) or "").strip()]

    def authenticate(self, credentials: dict) -> dict:
        """Return credentials ready for use, or raise :class:`AuthError`.

        An integration that uses a short-lived token refreshes it here.
        """
        problems = self.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        return dict(credentials or {})

    def refresh_credentials(self, credentials: dict) -> dict | None:
        """New credentials after a 401 answer, or ``None`` when a refresh is not possible."""
        return None

    # -- work
    def execute(self, action: str, inputs: dict, context: dict, http) -> Any:
        """Run one action and return its data. ``http`` is the shared client."""
        raise NotImplementedError(f"{self.name or self.key} cannot run '{action}' yet.")

    def __repr__(self) -> str:                    # pragma: no cover - debugging aid
        return f"<Integration {self.key}>"


__all__ = ["ActionError", "ActionSpec", "AuthError", "CredentialError", "InputField",
           "Integration", "IntegrationError", "IntegrationResult", "IntegrationTimeout",
           "ServiceError"]
