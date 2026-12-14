"""Load the credentials of one integration for one run.

A workflow node keeps a connection id, never a key. The credentials live once in the
workspace's encrypted ``credentials/`` folder (see ``services.connections``). This
class turns that record into the plain values an integration needs, and merges any
inline values a node saved.

Plain Python, no Qt.
"""
from __future__ import annotations

from .base import CredentialError


class ConnectionManager:
    """Find a saved connection and give its values to an integration."""

    def __init__(self, store=None, lookup=None, inline=None):
        self.store = store
        self.lookup = lookup
        self.inline = dict(inline or {})

    def credentials(self, integration, connection_id: str = "") -> dict:
        values: dict = {}
        connection_id = str(connection_id or "").strip()
        if connection_id and self.store is not None:
            values = dict(self.store.values(connection_id) or {})
            if not values:
                raise CredentialError(
                    "The connection this step uses was removed. Choose another one.")
        elif connection_id and self.lookup is not None:
            record = self.lookup(connection_id) or {}
            values = dict(record.get("values") or record.get("config") or {})
        values.update(self.inline)
        if not values:
            raise CredentialError(
                f"Choose a connection for {integration.name}. The connection keeps the "
                f"sign-in details out of the workflow file.")
        return values

    def list_for(self, connection_type: str = "") -> list[dict]:
        """Saved connections of one type (all connections when the type is empty)."""
        if self.store is None:
            return []
        return self.store.list(connection_type or None)

    @staticmethod
    def connection_type(integration) -> str:
        return str(getattr(integration, "connection_type", "") or "")


__all__ = ["ConnectionManager"]
