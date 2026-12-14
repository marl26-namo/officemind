"""The ``.flow`` document: a workflow stored as JSON.

A ``.flow`` file holds everything about one workflow: its nodes, how they are
connected, where they sit on the canvas, and the ids of the people and agents it
belongs to. The people and agents are not stored here: they will come from the
online database, so the flow keeps only their ids (plus a readable snapshot for
display while that database is not reachable).

The file on disk is the encrypted form of this JSON (see ``workspace.py``)::

    {
      "format": "officemind.flow", "version": 1,
      "id": "wf_3f9a1c2b7d10",
      "name": "Purchase approval",
      "status": "draft",
      "trigger": "manual",
      "links": {
        "organisation_id": "org_...",
        "agent_id": "ag-procure",
        "employee_id": "emp-tendai",
        "agent": {"name": "...", "employee": "...", "position": "...", "department": "..."}
      },
      "nodes": [
        {"id": "n_01", "type": "manual", "name": "Manual trigger", "subtitle": "Trigger",
         "trigger": true, "x": -430.0, "y": 0.0,
         "connections": {"in": [], "out": [{"port": 0, "to": "n_02"}]}}
      ],
      "edges": [{"id": "e_01", "from": "n_01", "port": 0, "to": "n_02"}],
      "stats": {"runs": 0, "last_run": ""},
      "created": "...", "modified": "..."
    }

Plain Python, no Qt.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

FLOW_FORMAT = "officemind.flow"
FLOW_VERSION = 1
STATUSES = ("running", "active", "paused", "draft", "failed")


class FlowError(ValueError):
    """The data is not a valid workflow."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def new_flow(name: str, *, organisation_id: str = "", agent_id: str = "", employee_id: str = "",
             agent: dict | None = None, trigger: str = "manual") -> dict:
    now = _now()
    return {
        "format": FLOW_FORMAT, "version": FLOW_VERSION, "id": new_id("wf"),
        "name": name.strip(), "status": "draft", "trigger": trigger,
        "links": {"organisation_id": organisation_id, "agent_id": agent_id,
                  "employee_id": employee_id, "agent": dict(agent or {})},
        "nodes": [], "edges": [], "stats": {"runs": 0, "last_run": ""},
        "created": now, "modified": now,
    }


def with_connections(nodes: list[dict], edges: list[dict]) -> list[dict]:
    """Return ``nodes`` with each node's incoming and outgoing links filled in."""
    summary = {n["id"]: {"in": [], "out": []} for n in nodes}
    for edge in edges:
        if edge["from"] in summary:
            summary[edge["from"]]["out"].append({"port": edge["port"], "to": edge["to"]})
        if edge["to"] in summary:
            summary[edge["to"]]["in"].append({"port": edge["port"], "from": edge["from"]})
    result = []
    for node in nodes:
        item = {k: v for k, v in node.items() if k != "connections"}
        item["connections"] = summary[node["id"]]
        result.append(item)
    return result


def validate(flow: object) -> dict:
    """Check the structure and return the flow, or raise ``FlowError``."""
    if not isinstance(flow, dict) or flow.get("format") != FLOW_FORMAT:
        raise FlowError("This is not an OfficeMind workflow.")
    try:
        version = int(flow.get("version", 0))
    except (TypeError, ValueError):
        raise FlowError("The workflow version is not valid.") from None
    if version > FLOW_VERSION:
        raise FlowError("This workflow was made by a newer version of OfficeMind.")
    nodes, edges = flow.get("nodes"), flow.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise FlowError("The workflow has no node list.")
    ids = set()
    for node in nodes:
        if not isinstance(node, dict) or not node.get("id") or not node.get("type"):
            raise FlowError("A node is missing its id or type.")
        if node["id"] in ids:
            raise FlowError(f"Node id {node['id']} is used twice.")
        ids.add(node["id"])
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("from") not in ids or edge.get("to") not in ids:
            raise FlowError("A connection points at a node that does not exist.")
    flow.setdefault("links", {})
    flow["links"].setdefault("agent_id", "")
    flow["links"].setdefault("employee_id", "")
    flow.setdefault("status", "draft")
    flow.setdefault("stats", {"runs": 0, "last_run": ""})
    if flow["status"] not in STATUSES:
        flow["status"] = "draft"
    return flow


def touch(flow: dict) -> dict:
    flow["modified"] = _now()
    return flow
