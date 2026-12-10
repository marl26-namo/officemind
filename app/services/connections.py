"""Central connections: one saved, named set of settings and secrets per service account.

A connection (for example "My provider (Live)") lives once in ``credentials/`` and any number
of workflow nodes point to it by id, so a key is changed in one place and deleting a node never
deletes a key. Plain Python, no Qt.
"""
from __future__ import annotations

from .datastore import RecordStore, new_id
from .integrations import INTEGRATION_TYPES, clean_config, validate_integration
from .workspace import WorkspaceError


class ConnectionStore:
    PREFIX = "conn_"

    def __init__(self, workspace):
        self.workspace = workspace
        self.store = RecordStore(workspace, "credentials")

    def list(self, type_name: str | None = None) -> list[dict]:
        items = [r for r in self.store.list() if str(r.get("id", "")).startswith(self.PREFIX)]
        if type_name:
            items = [r for r in items if r.get("type") == type_name]
        return sorted(items, key=lambda r: r.get("name", "").casefold())

    def get(self, connection_id: str) -> dict | None:
        if not connection_id or not connection_id.startswith(self.PREFIX):
            return None
        return self.store.get(connection_id)

    def values(self, connection_id: str) -> dict:
        return (self.get(connection_id) or {}).get("values", {})

    def _names(self, skip: str = "") -> list[str]:
        return [r["name"] for r in self.list() if r["id"] != skip]

    def validate(self, name: str, type_name: str, values: dict, skip: str = "") -> dict[str, str]:
        return validate_integration(type_name, name, values, self._names(skip))

    def save(self, name: str, type_name: str, values: dict, connection_id: str = "") -> dict:
        errors = self.validate(name, type_name, values, connection_id)
        if errors:
            raise ValueError("; ".join(errors.values()))
        record = self.get(connection_id) if connection_id else None
        record = record or {"id": new_id("conn")}
        record.update(name=name.strip(), type=type_name, values=clean_config(type_name, values))
        return self.store.put(record)

    def remove(self, connection_id: str) -> None:
        if self.get(connection_id):
            self.store.delete(connection_id)

    # -- which workflows use a connection
    def usage(self, connection_id: str) -> list[str]:
        """Names of workflows with a node that points at this connection."""
        if self.workspace is None:
            return []
        names = []
        for stem in self.workspace.flow_stems():
            try:
                flow = self.workspace.load_flow(stem)
            except (WorkspaceError, OSError):
                continue
            if any((n.get("config") or {}).get("connection_id") == connection_id for n in flow.get("nodes", [])):
                names.append(flow.get("name", stem))
        return names

    @staticmethod
    def types() -> list[str]:
        return list(INTEGRATION_TYPES)
