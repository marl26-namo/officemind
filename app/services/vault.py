"""Credential vault: secrets live in ``credentials/``, never inside ``.flow`` files.

A node's settings can hold secrets (API keys, tokens, passwords, database URLs). When a
workflow is saved, :func:`strip` removes them from the node config and the vault keeps them in
one encrypted record per node (``cred_<flow>_<node>``). When the workflow is opened,
:func:`hydrate` puts them back. So a ``.flow`` file can be shared or inspected without
exposing keys, and deleting a node (or workflow) deletes its secrets.

Plain Python, no Qt.
"""
from __future__ import annotations

import copy

from .datastore import RecordStore

SECRET_KEYS = {"token", "password", "api_key", "api_secret", "client_secret", "secret"}
_SEP = "/"


def _is_secret(path: list, value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    name = path[-1]
    if name in SECRET_KEYS:
        return True
    if len(path) >= 2 and path[-2] == "auth" and name == "key":        # endpoint "API key" auth
        return True
    return len(path) >= 2 and path[-2] == "connection" and name == "connection"   # database URL


def strip(config):
    """Return ``(clean_config, secrets)``; ``secrets`` maps a path to the removed value."""
    secrets: dict[str, str] = {}

    def walk(node, path):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                p = path + [k]
                if _is_secret(p, v):
                    secrets[_SEP.join(map(str, p))] = v
                    out[k] = ""
                else:
                    out[k] = walk(v, p)
            return out
        if isinstance(node, list):
            return [walk(v, path + [i]) for i, v in enumerate(node)]
        return node

    return walk(copy.deepcopy(config), []), secrets


def hydrate(config, secrets: dict[str, str]):
    """Put ``secrets`` (from :func:`strip`) back into a copy of ``config``."""
    config = copy.deepcopy(config)
    for path, value in secrets.items():
        parts = path.split(_SEP)
        node = config
        try:
            for part in parts[:-1]:
                node = node[int(part)] if isinstance(node, list) else node[part]
            last = parts[-1]
            if isinstance(node, list):
                node[int(last)] = value
            else:
                node[last] = value
        except (KeyError, IndexError, ValueError, TypeError):
            continue          # the setting was removed since; drop the stale secret
    return config


class CredentialVault:
    def __init__(self, workspace):
        self.store = RecordStore(workspace, "credentials")

    @staticmethod
    def record_id(flow_id: str, node_id: str) -> str:
        return f"cred_{flow_id}_{node_id}"

    def save_node(self, flow_id: str, node_id: str, secrets: dict) -> None:
        rid = self.record_id(flow_id, node_id)
        if secrets:
            self.store.put({"id": rid, "flow": flow_id, "node": node_id, "secrets": secrets})
        else:
            self.store.delete(rid)

    def load_node(self, flow_id: str, node_id: str) -> dict:
        record = self.store.get(self.record_id(flow_id, node_id)) or {}
        return record.get("secrets", {})

    def forget_missing(self, flow_id: str, keep_node_ids: set) -> None:
        for record in self.store.list():
            if record.get("flow") == flow_id and record.get("node") not in keep_node_ids:
                self.store.delete(record["id"])

    def forget_flow(self, flow_id: str) -> None:
        self.forget_missing(flow_id, set())

    # -- whole node lists, as stored in a flow
    def strip_nodes(self, flow_id: str, nodes: list[dict]) -> list[dict]:
        """Nodes safe to write into the ``.flow`` file; their secrets go to the vault."""
        clean = []
        for node in nodes:
            item = dict(node)
            if isinstance(item.get("config"), dict) and item["config"]:
                item["config"], secrets = strip(item["config"])
                self.save_node(flow_id, item["id"], secrets)
            clean.append(item)
        self.forget_missing(flow_id, {n["id"] for n in nodes})
        return clean

    def hydrate_nodes(self, flow_id: str, nodes: list[dict]) -> list[dict]:
        out = []
        for node in nodes:
            item = dict(node)
            if isinstance(item.get("config"), dict):
                secrets = self.load_node(flow_id, item["id"])
                if secrets:
                    item["config"] = hydrate(item["config"], secrets)
            out.append(item)
        return out
