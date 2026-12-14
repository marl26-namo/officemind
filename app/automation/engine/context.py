"""The data that moves from node to node during one run.

A context is a dictionary with helpers. A node reads from it (``get``, ``render``)
and its output is added to the context of the nodes that follow it. The same
templating as the rest of the app is used, so ``{{customer.name}}`` works in a
workflow built in the canvas.

Plain Python, no Qt.
"""
from __future__ import annotations

import copy

from ...services.executor import lookup
from .expressions import resolve


class ContextError(KeyError):
    """A value that a step asked for is not in the run's data."""


class ExecutionContext:
    """The input and output data of a node during one run."""

    __slots__ = ("data", "run_id", "flow_id", "node_id")

    def __init__(self, data: dict | None = None, *, run_id: str = "", flow_id: str = "",
                 node_id: str = ""):
        self.data = dict(data or {})
        self.run_id, self.flow_id, self.node_id = run_id, flow_id, node_id

    # -- reading
    def get(self, path: str, default=None):
        """A value by dotted path (``customer.name``); ``default`` when it is missing."""
        value = lookup(self.data, str(path))
        return default if value is None else value

    def __getitem__(self, path: str):
        value = lookup(self.data, str(path))
        if value is None:
            raise ContextError(f"There is no value at '{path}' in this run.")
        return value

    def __contains__(self, path: str) -> bool:
        return lookup(self.data, str(path)) is not None

    def __iter__(self):
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)

    # -- writing
    def set(self, key: str, value) -> "ExecutionContext":
        self.data[str(key)] = value
        return self

    def update(self, values: dict | None) -> "ExecutionContext":
        self.data.update(dict(values or {}))
        return self

    # -- helpers
    def render(self, text) -> str:
        """Fill ``{{tokens}}`` in text from this context (see :mod:`expressions`)."""
        return resolve(text, self.data, run_id=self.run_id, flow_id=self.flow_id)

    def snapshot(self) -> dict:
        """A copy of the data, safe to store in a run record."""
        return copy.deepcopy(self.data)

    def child(self, values: dict | None = None, node_id: str = "") -> "ExecutionContext":
        """A new context with this data plus ``values`` (the node's output)."""
        return ExecutionContext({**self.data, **(values or {})}, run_id=self.run_id,
                                flow_id=self.flow_id, node_id=node_id)

    @staticmethod
    def merge(contexts) -> dict:
        """Join the data of several branches (later contexts win on a shared key)."""
        merged: dict = {}
        for item in contexts or []:
            if isinstance(item, ExecutionContext):
                merged.update(item.snapshot())
            elif isinstance(item, dict):
                merged.update(item)
        return merged

    def __repr__(self) -> str:                    # pragma: no cover - debugging aid
        keys = ", ".join(sorted(self.data)[:6])
        return f"ExecutionContext(node={self.node_id!r}, keys=[{keys}])"
