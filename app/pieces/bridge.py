"""Turn a piece into the integration interface the workflow engine already uses.

A piece is the design; the engine asks for an integration with actions, a
credential check, a sign-in and a ``execute`` method. This adapter is the one
small bridge between them, so no engine code changes when a piece is added and
older provider integrations keep working unchanged.

Plain Python, no Qt.
"""
from __future__ import annotations

from ..automation.integrations.base import CredentialError, Integration
from ..automation.integrations.registry import IntegrationRegistry, default_registry
from .core import ActionContext
from .registry import default_piece_registry


class PieceIntegration(Integration):
    """One piece, seen by the engine as a normal integration."""

    def __init__(self, piece):
        self.piece = piece
        self.key = piece.key
        self.name = piece.name
        self.description = piece.description
        self.category = piece.category
        self.connection_type = piece.connection_type or piece.name
        self.color = piece.color
        self.glyph = piece.glyph

    def actions(self) -> tuple:
        return tuple(action.spec() for action in self.piece.actions())

    def triggers(self) -> tuple:
        return tuple(trigger.spec() for trigger in self.piece.triggers())

    def credential_keys(self) -> tuple:
        return tuple(prop.key for prop in self.piece.auth.props() if prop.required)

    def validate_credentials(self, credentials: dict) -> list[str]:
        return self.piece.auth.validate(credentials or {})

    def authenticate(self, credentials: dict) -> dict:
        problems = self.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        return self.piece.auth.prepare(credentials or {})

    def refresh_credentials(self, credentials: dict) -> dict | None:
        from ..automation.integrations.http import HttpClient
        return self.piece.auth.refresh(credentials or {}, HttpClient())

    def execute(self, action: str, inputs: dict, context: dict, http):
        handler = self.piece.action(action)
        if handler is None:
            raise CredentialError(f"{self.name} has no action '{action}'.")
        return handler.execute(ActionContext(auth=dict(context or {}),
                                            props=dict(inputs or {}),
                                            http=http, run=dict(context or {})))


def register_pieces(registry: IntegrationRegistry | None = None,
                    pieces=None) -> IntegrationRegistry:
    """Publish every piece in the engine's registry (existing keys win)."""
    registry = registry or default_registry()
    source = pieces if pieces is not None else default_piece_registry().all()
    for piece in source:
        if getattr(piece, "engine_visible", True) and not registry.known(piece.key):
            registry.register(PieceIntegration(piece))
    return registry


__all__ = ["PieceIntegration", "register_pieces"]
