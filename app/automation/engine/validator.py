"""Check a workflow before it runs.

Errors stop a run before its first step: a missing node, a connection to a node that
does not exist, a loop, or no place to start. Warnings do not stop the run; they name
a step whose settings are not complete yet, so a person can fix it first.

Plain Python, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...services import node_config as nc
from .graph import Graph, GraphError


@dataclass(frozen=True)
class Issue:
    severity: str        # "error" stops a run; "warning" does not
    code: str
    message: str
    node_id: str = ""

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def as_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code,
                "message": self.message, "node_id": self.node_id}


class WorkflowError(ValueError):
    """The workflow cannot run. ``issues`` holds every error found."""

    def __init__(self, issues: list[Issue]):
        self.issues = list(issues)
        text = "; ".join(i.message for i in self.issues if i.is_error) or "The workflow is not valid."
        super().__init__("This workflow cannot run: " + text)


def _error(code: str, message: str, node_id: str = "") -> Issue:
    return Issue("error", code, message, node_id)


def _warning(code: str, message: str, node_id: str = "") -> Issue:
    return Issue("warning", code, message, node_id)


def validate(flow: object, registry=None) -> list[Issue]:
    """Every problem found in ``flow``, worst first. An empty list means it is ready."""
    from ..nodes.registry import default_registry

    issues: list[Issue] = []
    if not isinstance(flow, dict):
        return [_error("not_a_workflow", "This is not a workflow.")]
    nodes, edges = flow.get("nodes"), flow.get("edges")
    if nodes is None:
        nodes = []
    if edges is None:
        edges = []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return [_error("bad_lists", "The workflow nodes and connections must be lists.")]
    if not nodes:
        return [_error("no_nodes", "The workflow has no steps. Add a trigger first.")]

    ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            issues.append(_error("bad_node", "A step is not a node."))
            continue
        node_id, node_type = str(node.get("id") or ""), str(node.get("type") or "")
        if not node_id or not node_type:
            issues.append(_error("bad_node", "A step is missing its id or type."))
            continue
        if node_id in ids:
            issues.append(_error("duplicate_id", f"Node id {node_id} is used twice.", node_id))
        ids.add(node_id)
    if any(i.is_error for i in issues):
        return issues

    try:
        graph = Graph(nodes, edges)
        order = graph.topological_order()
    except GraphError as exc:
        return [_error("bad_graph", str(exc))]

    start = graph.start_node()
    if start is None:
        issues.append(_error("no_start", "The workflow has no start step."))
    else:
        if not start.get("trigger"):
            issues.append(_warning(
                "no_trigger",
                f"'{start.get('name') or start['id']}' is not a trigger. A run still starts there.",
                start["id"]))
        for node_id in graph.unreachable_from(start["id"]):
            node = graph.node(node_id)
            issues.append(_warning(
                "unreachable",
                f"'{node.get('name') or node_id}' cannot be reached from the start step.",
                node_id))

    nodes_by_id = {n["id"]: n for n in nodes}
    node_registry = registry or default_registry()
    for node_id in order:
        node = nodes_by_id[node_id]
        try:
            config = nc.ensure_config(node["type"], node.get("config"))
            instance = node_registry.resolve(node["type"])
            problems = instance.validate(config, node)
        except Exception as exc:                       # a bad node must not hide the rest
            problems = [str(exc) or "This step could not be checked."]
        for problem in problems:
            issues.append(_warning("node_config", problem, node_id))

    return issues


def validate_or_raise(flow: object, registry=None) -> list[Issue]:
    """Check the workflow and raise :class:`WorkflowError` if it cannot run."""
    issues = validate(flow, registry)
    errors = [i for i in issues if i.is_error]
    if errors:
        raise WorkflowError(errors)
    return issues
