"""The one interface every node uses.

A node gets three things: its settings, the run context (data from earlier nodes) and
the run services (mail, workspace, approvals ...). It returns a :class:`NodeResult`.
The result carries the output, a status, and an optional output port, so a condition
can choose a branch without the engine knowing what a condition is.

Adding a new node kind therefore means writing one class with one method::

    class MyNode(BaseNode):
        type = "my_node"
        def execute(self, node, config, context, runtime):
            return NodeResult(output={"hello": context.get("name")})

Plain Python, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# A step ends in one of these states. ``waiting`` means the branch is paused
# (for example an approval was asked for) and the rest of the run can go on.
STATUSES = ("success", "error", "skipped", "waiting")
# A whole node may also be stopped by the user, or never be reached.
NODE_STATUSES = STATUSES + ("stopped", "not_run")


@dataclass
class NodeResult:
    """What a node hands back to the engine."""

    status: str = "success"
    output: Any = None
    port: int | None = None          # which outgoing connection to follow (0, 1, ...)
    note: str = ""                   # one line for the run log
    requests: list = field(default_factory=list)   # outward calls, for the log
    stop_run: bool = False           # a Stop step asks the engine to end the run

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"Unknown node status {self.status!r}.")

    @property
    def failed(self) -> bool:
        return self.status == "error"

    def envelope(self, node_id: str, node_type: str, node_input: dict | None = None) -> dict:
        """The standard shape of one node in a run log."""
        return {
            "node_id": node_id,
            "type": node_type,
            "input": node_input if node_input is not None else {},
            "output": self.output,
            "status": self.status,
            "port": self.port,
            "note": self.note,
        }


class BaseNode:
    """One executable step of a workflow."""

    type = ""
    profile = ""          # the settings form this node uses (see services.node_config)
    category = "action"   # trigger | action | logic | data | ai | integration
    title = ""            # full name in the palette
    description = ""      # one line for the palette and the docs
    inputs = ("data",)    # what the node reads from the run data
    outputs = ("data",)   # what the node writes to the run data

    def __init__(self, key: str = ""):
        # ``key`` is the catalog key of the node in the flow. It differs from ``type``
        # for integration nodes, whose type is the saved integration.
        self.key = key or self.type

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        """Things missing before this node can run. Empty when it is ready."""
        return []

    def execute(self, node: dict, config: dict, context, runtime) -> NodeResult:
        raise NotImplementedError(f"{self.__class__.__name__} has no execute method.")

    def describe(self) -> str:
        return self.key or self.type

    def schema(self) -> dict:
        """The standard definition of this node kind, for the UI and the docs."""
        return {"type": self.key or self.type, "title": self.title or self.key or self.type,
                "category": self.category, "description": self.description,
                "inputs": list(self.inputs), "outputs": list(self.outputs)}

    def __repr__(self) -> str:                    # pragma: no cover - debugging aid
        return f"<{self.__class__.__name__} {self.key or self.type}>"
