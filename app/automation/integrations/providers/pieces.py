"""Native pieces, published to the workflow engine.

Every piece that a workflow can run on its own becomes an integration, with its
actions and its sign-in form. The engine, the canvas and the connections page
do not change. A piece that needs a server endpoint instead (the MCP Server
piece) stays out until that endpoint exists.
"""
from __future__ import annotations

from ....pieces import PieceIntegration, default_piece_registry

INTEGRATIONS = tuple(
    PieceIntegration(piece) for piece in default_piece_registry().all()
    if getattr(piece, "engine_visible", True)
)
