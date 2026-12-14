"""Adapter for the existing node behaviour in ``app.services.executor``.

Every node kind that already works (HTTP, mail, documents, approvals, agents, the
database check) keeps its code there. This class runs that code through the new
interface, so the engine gets a standard result while the old behaviour stays
unchanged and tested.

A new node should NOT use this class. Write a real node with its own ``execute``
method instead (see ``logic/code.py``).
"""
from __future__ import annotations

from ...services import node_config as nc
from ...services.runs import mask
from .base import BaseNode, NodeResult


def _output_of(before: dict, after: dict) -> dict:
    """The keys a step added or changed, put in the standard output shape."""
    output = {}
    for key, value in after.items():
        if key not in before or before[key] != value:
            output[key] = value
    return output


class LegacyNode(BaseNode):
    """Runs a node through the existing executor and returns a ``NodeResult``."""

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        return nc.problems(self.key, config)

    def execute(self, node: dict, config: dict, context, runtime) -> NodeResult:
        executor = runtime.legacy()
        # A run that continues after an approval keeps the files the first part made.
        carried = context.get("created_documents")
        if isinstance(carried, list):
            executor.created_documents = [str(p) for p in carried if str(p or "").strip()]
        before = context.snapshot()
        step = executor._step({**node, "config": config}, before)   # noqa: SLF001
        output = _output_of(before, step.get("context") or {})
        status = str(step.get("status") or "success")
        note = str(step.get("note") or "")
        return NodeResult(status=status, output=output, port=step.get("port"), note=note,
                          requests=mask(step.get("requests") or []))
