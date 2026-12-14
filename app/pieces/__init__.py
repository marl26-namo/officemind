"""Native pieces: the Activepieces design, in plain Python.

Activepieces builds every app from the same small parts:

    piece     the app itself (Slack, a database, an MCP server)
    auth      how a person signs in (none, secret text, basic, custom, OAuth2)
    action    one thing the app can do, with typed inputs
    trigger   an event that starts a flow, with typed inputs

OfficeMind now uses the same design. A piece is one Python file in
``app/pieces/library/`` and declares a ``PIECES`` tuple. The workflow engine,
the canvas and the connections page do not change when a piece is added.

The existing integrations in ``app.automation.integrations.providers`` keep
their behaviour: :mod:`app.pieces.bridge` turns every piece into the same
integration interface the engine already uses.

Plain Python, no Qt.
"""
from __future__ import annotations

from .bridge import PieceIntegration, register_pieces
from .core import (Action, ActionContext, ApiKeyAuth, Auth, BasicAuth, CustomAuth,
                   NoneAuth, OAuth2Auth, Piece, Prop, Property, SecretTextAuth, Trigger)
from .registry import PieceRegistry, default_piece_registry

__all__ = [
    "Action", "ActionContext", "ApiKeyAuth", "Auth", "BasicAuth", "CustomAuth",
    "NoneAuth", "OAuth2Auth", "Piece", "PieceIntegration", "PieceRegistry", "Prop",
    "Property", "SecretTextAuth", "Trigger", "default_piece_registry",
    "register_pieces",
]
