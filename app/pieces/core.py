"""The parts every piece is built from: auth, props, actions, triggers.

This is the Activepieces model in plain Python:

* :class:`Auth` says how a person signs in and turns the saved connection
  values into the request headers an action needs.
* :class:`Prop` is one typed input of an action or a trigger.
* :class:`Action` is one thing an app can do.
* :class:`Trigger` is one event that can start a flow.
* :class:`Piece` is the app that holds its actions and triggers.

Nothing here imports the engine, Qt or a network library. A piece gets a
context (its sign-in values, its inputs and an ``http`` client) when it runs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..automation.integrations.base import (ActionError, ActionSpec, CredentialError,
                                            InputField, ServiceError)

EMPTY = (None, "")


# --------------------------------------------------------------------- props
@dataclass(frozen=True)
class Prop:
    """One input, shown as a field in the node's settings panel."""

    key: str
    display: str
    kind: str = "text"            # text | textarea | number | boolean | select | json
    required: bool = False
    default: Any = ""
    description: str = ""
    options: tuple = ()

    def field(self) -> InputField:
        kind = self.kind if self.kind in ("text", "textarea", "number", "boolean",
                                          "select", "json") else "text"
        return InputField(self.key, self.display, kind, self.required, self.default,
                          tuple(self.options), self.description)


class Property:
    """The prop builders: ``Property.ShortText(...)``, as in Activepieces."""

    @staticmethod
    def ShortText(display: str, required: bool = False, description: str = "",
                  default: Any = "") -> Prop:
        return Prop(_key(display), display, "text", required, default, description)

    @staticmethod
    def LongText(display: str, required: bool = False, description: str = "",
                 default: Any = "") -> Prop:
        return Prop(_key(display), display, "textarea", required, default, description)

    @staticmethod
    def Number(display: str, required: bool = False, description: str = "",
               default: Any = "") -> Prop:
        return Prop(_key(display), display, "number", required, default, description)

    @staticmethod
    def Checkbox(display: str, required: bool = False, description: str = "",
                 default: bool = False) -> Prop:
        return Prop(_key(display), display, "boolean", required, default, description)

    @staticmethod
    def Json(display: str, required: bool = False, description: str = "",
             default: Any = "{}") -> Prop:
        return Prop(_key(display), display, "json", required, default, description)

    @staticmethod
    def StaticDropdown(display: str, options: tuple, required: bool = False,
                       default: Any = "", description: str = "") -> Prop:
        return Prop(_key(display), display, "select", required,
                    default or (options[0] if options else ""), description, tuple(options))

    @staticmethod
    def SecretText(display: str, required: bool = True, description: str = "") -> Prop:
        return Prop(_key(display), display, "text", required, "", description)


def _key(display: str) -> str:
    """A stable field key from its display name ("Server URL" -> "server_url")."""
    out = []
    for char in (display or "").strip().lower():
        out.append(char if char.isalnum() else "_")
    return "".join(out).strip("_") or "field"


# ---------------------------------------------------------------------- auth
class Auth:
    """How a person signs in to the piece."""

    kind = "none"                 # none | secret_text | basic | custom | oauth2
    label = "Not needed"

    def props(self) -> tuple:
        """The connection fields this sign-in needs."""
        return ()

    def validate(self, values: dict) -> list[str]:
        """Missing or wrong connection values. Empty when the connection is ready."""
        return []

    def prepare(self, values: dict) -> dict:
        """The values an action needs, with request headers ready to use."""
        return dict(values or {})

    def refresh(self, values: dict, http=None) -> dict | None:
        """New values after an expired token, or None when a refresh is not possible."""
        return None


class NoneAuth(Auth):
    kind = "none"
    label = "Not needed"


class SecretTextAuth(Auth):
    kind = "secret_text"

    def __init__(self, key: str = "api_key", display: str = "API key"):
        self.key, self.display = key, display

    def props(self) -> tuple:
        return (Prop(self.key, self.display, "text", True),)

    def validate(self, values: dict) -> list[str]:
        value = str((values or {}).get(self.key) or "").strip()
        return [] if value else [f"Enter the {self.display.lower()}."]


class BasicAuth(Auth):
    kind = "basic"

    def props(self) -> tuple:
        return (Prop("username", "Username", "text", True),
                Prop("password", "Password", "text", True))

    def validate(self, values: dict) -> list[str]:
        values = values or {}
        missing = [name for name in ("username", "password")
                   if not str(values.get(name) or "").strip()]
        return [f"Enter the {name}." for name in missing]


class ApiKeyAuth(Auth):
    kind = "secret_text"

    def __init__(self, header: str = "X-API-Key"):
        self.header = header

    def props(self) -> tuple:
        return (Prop("api_key", "API key", "text", True),
                Prop("header_name", "Header name", "text", False, self.header))

    def validate(self, values: dict) -> list[str]:
        return [] if str((values or {}).get("api_key") or "").strip() \
            else ["Enter the API key."]


class CustomAuth(Auth):
    kind = "custom"

    def __init__(self, fields: tuple = ()):
        self.fields = tuple(fields)

    def props(self) -> tuple:
        return self.fields

    def validate(self, values: dict) -> list[str]:
        values = values or {}
        out = []
        for prop in self.fields:
            if prop.required and str(values.get(prop.key) or "").strip() == "":
                out.append(f"Enter {prop.display.lower()}.")
        return out


class OAuth2Auth(Auth):
    """OAuth2 with a refresh token. The token URL is called when a token expires."""

    kind = "oauth2"

    def __init__(self, auth_url: str = "", token_url: str = "", scope: str = "",
                 client_id_key: str = "client_id", client_secret_key: str = "client_secret"):
        self.auth_url, self.token_url, self.scope = auth_url, token_url, scope
        self.client_id_key, self.client_secret_key = client_id_key, client_secret_key

    def props(self) -> tuple:
        return (Prop(self.client_id_key, "Client ID", "text", True),
                Prop(self.client_secret_key, "Client secret", "text", True),
                Prop("token", "Access token", "text", False),
                Prop("refresh_token", "Refresh token", "text", False),
                Prop("scopes", "Scopes", "text", False, self.scope))

    def validate(self, values: dict) -> list[str]:
        values = values or {}
        if str(values.get("token") or "").strip():
            return []
        if str(values.get("refresh_token") or "").strip():
            return []
        return ["Sign in, or paste an access token."]

    def prepare(self, values: dict) -> dict:
        return dict(values or {})

    def refresh(self, values: dict, http=None) -> dict | None:
        values = values or {}
        refresh_token = str(values.get("refresh_token") or "").strip()
        if not refresh_token or not self.token_url or http is None:
            return None
        answer = http.request("POST", self.token_url, data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": str(values.get(self.client_id_key) or ""),
            "client_secret": str(values.get(self.client_secret_key) or ""),
        })
        data = answer.data if isinstance(answer.data, dict) else {}
        token = str(data.get("access_token") or "")
        if not token:
            return None
        return {**values, "token": token,
                "refresh_token": str(data.get("refresh_token") or refresh_token)}


# ------------------------------------------------------------------- context
@dataclass
class ActionContext:
    """What one action gets when it runs."""

    auth: dict = field(default_factory=dict)       # the prepared connection values
    props: dict = field(default_factory=dict)      # the typed action inputs
    http: Any = None                               # the shared HTTP client
    run: dict = field(default_factory=dict)        # flow id, run id, dry_run, data

    def value(self, key: str, default: Any = "") -> Any:
        return self.props.get(key, self.auth.get(key, default))


# ------------------------------------------------------------------- actions
@dataclass
class Action:
    """One thing the piece can do."""

    name: str
    display_name: str
    description: str = ""
    props: tuple = ()
    run: Callable[[ActionContext], Any] = None
    save_as: str = "result"
    changes_data: bool = False

    def spec(self) -> ActionSpec:
        return ActionSpec(self.name, self.display_name, self.description,
                          tuple(p.field() for p in self.props), self.save_as,
                          self.changes_data)

    def execute(self, context: ActionContext):
        if self.run is None:
            raise ActionError(f"{self.display_name} is not written yet.")
        return self.run(context)


@dataclass
class Trigger:
    """An event that starts a flow."""

    name: str
    display_name: str
    description: str = ""
    type: str = "webhook"         # webhook | poll | manual
    props: tuple = ()
    event: str = ""

    def spec(self) -> ActionSpec:
        return ActionSpec(self.name, self.display_name, self.description,
                          tuple(p.field() for p in self.props), "trigger")


# --------------------------------------------------------------------- piece
class Piece:
    """One app, with its sign-in, its actions and its triggers."""

    key: str = ""
    name: str = ""
    description: str = ""
    category: str = "Apps"
    color: str = "#6b7280"
    glyph: str = "plug"
    connection_type: str = ""     # the saved-connection form in services.integrations
    auth: Auth = NoneAuth()
    engine_visible: bool = True   # False for a piece that a workflow cannot run alone

    def actions(self) -> tuple:
        return ()

    def triggers(self) -> tuple:
        return ()

    def action(self, name: str) -> Action | None:
        wanted = str(name or "").strip()
        return next((a for a in self.actions() if a.name == wanted), None)

    def trigger(self, name: str) -> Trigger | None:
        wanted = str(name or "").strip()
        return next((t for t in self.triggers() if t.name == wanted), None)

    def __repr__(self) -> str:                    # pragma: no cover - debugging aid
        return f"<Piece {self.key}>"


__all__ = [
    "Action", "ActionContext", "ApiKeyAuth", "Auth", "BasicAuth", "CustomAuth",
    "NoneAuth", "OAuth2Auth", "Piece", "Prop", "Property", "SecretTextAuth", "Trigger",
    "ActionError", "CredentialError", "ServiceError",
]
