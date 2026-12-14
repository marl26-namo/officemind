"""Import, export and duplicate workflows.

A file for one workflow, or for several at once, keeps the readable JSON of a
``.flow`` document in a small bundle. Import makes fresh ids, so the same file can
be imported twice and both copies work. Secrets never travel in a ``.flow`` file:
they live in the workspace vault, so the person connects the account again after an
import into another workspace.

Plain Python, no Qt.
"""
from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timezone

from ...services import flows

BUNDLE_FORMAT = "officemind.flow.bundle"
BUNDLE_VERSION = 1


class TransferError(ValueError):
    """The file is not a workflow export, or it is damaged."""


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _clean(flow: dict) -> dict:
    """A copy without the fields that describe the workspace, not the workflow."""
    item = copy.deepcopy(flow)
    for key in ("stem", "error", "runtime", "versions"):
        item.pop(key, None)
    return item


def bundle(flow_list: list[dict], *, app_version: str = "1.0") -> dict:
    """One file for one or more workflows."""
    if not flow_list:
        raise TransferError("There is no workflow to export.")
    checked = [flows.validate(_clean(flow)) for flow in flow_list]
    return {"format": BUNDLE_FORMAT, "version": BUNDLE_VERSION,
            "exported": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "app": f"OfficeMind {app_version}",
            "flows": copy.deepcopy(checked)}


def to_json(flow_list: list[dict]) -> str:
    return json.dumps(bundle(flow_list), ensure_ascii=False, indent=2)


def from_json(text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise TransferError("This file is not JSON.") from exc
    return import_bundle(data)


def import_bundle(data: dict) -> list[dict]:
    """Validated workflows with fresh ids, ready to save."""
    if isinstance(data, dict) and data.get("format") == flows.FLOW_FORMAT:
        data = {"format": BUNDLE_FORMAT, "version": BUNDLE_VERSION, "flows": [data]}
    if not isinstance(data, dict) or data.get("format") != BUNDLE_FORMAT:
        raise TransferError("This file is not an OfficeMind workflow export.")
    try:
        version = int(data.get("version", 0))
    except (TypeError, ValueError):
        raise TransferError("The export version is not valid.") from None
    if version > BUNDLE_VERSION:
        raise TransferError("This export was made by a newer version of OfficeMind.")
    items = data.get("flows")
    if not isinstance(items, list) or not items:
        raise TransferError("The export has no workflows.")
    return [duplicate(flow) for flow in items]


def duplicate(flow: dict, name: str = "") -> dict:
    """A copy with new workflow, node and edge ids. Connections follow the nodes."""
    source = _clean(flow)
    flows.validate(source)
    ids = {node["id"]: _new_id("n") for node in source["nodes"]}
    items = []
    for node in source["nodes"]:
        item = copy.deepcopy(node)
        item["id"] = ids[node["id"]]
        item.pop("connections", None)
        items.append(item)
    edges = []
    for index, edge in enumerate(source.get("edges") or []):
        edges.append({"id": _new_id("e"), "from": ids[edge["from"]],
                      "port": int(edge.get("port") or 0), "to": ids[edge["to"]]})
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    copy_flow = copy.deepcopy(source)
    copy_flow.update(id=_new_id("wf"), name=(name.strip() or _copy_name(source)),
                     nodes=flows.with_connections(items, edges), edges=edges,
                     status="draft", created=now, modified=now,
                     stats={"runs": 0, "last_run": ""})
    copy_flow.pop("template", None)
    return flows.validate(copy_flow)


def _copy_name(flow: dict) -> str:
    base = str(flow.get("name") or "Workflow").strip()
    return base if base.lower().endswith("copy") else f"{base} (copy)"


def export_file(path, flow_list: list[dict]) -> str:
    """Write the bundle as a ``.json`` file and return its path as text."""
    from pathlib import Path
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_json(flow_list), encoding="utf-8")
    return str(target)
