"""Automation engine (Phase 1): graph, validation, execution, run management.

This package is the foundation of the workflow platform. The canvas, the scheduler and
the run history all use it. Each node kind is a small class with one method
(``execute``), so a new integration is added by writing one class, not by changing the
engine.

Layout::

    app/automation/
    ├── engine/        workflow graph, context, validator, executor, scheduler
    ├── nodes/         base class, registry, triggers, actions, logic, integrations
    └── executions/    run manager, step manager, execution logger

The existing per-node behaviour (HTTP, mail, documents, approvals, agents) stays in
``app.services.executor``. A thin node adapter calls it, so nothing is rewritten and
older flows keep the same behaviour.

Plain Python, no Qt.
"""
from __future__ import annotations

from .engine.context import ExecutionContext
from .engine.executor import Runtime, WorkflowExecutor
from .engine.graph import Graph, GraphError
from .engine.scheduler import WorkflowScheduler
from .engine.validator import Issue, WorkflowError, validate, validate_or_raise
from .executions.run_manager import RunHandle, RunManager
from .nodes.base import BaseNode, NodeResult
from .nodes.registry import NodeRegistry, default_registry

__all__ = [
    "BaseNode", "ExecutionContext", "Graph", "GraphError", "Issue", "NodeRegistry",
    "NodeResult", "RunHandle", "RunManager", "Runtime", "WorkflowError",
    "WorkflowExecutor", "WorkflowScheduler", "default_registry", "run_workflow",
    "test_node", "validate", "validate_or_raise",
]

__version__ = "1.0"


def run_workflow(flow: dict, **options) -> dict:
    """Run one workflow and return its result (status, steps, node statuses)."""
    return WorkflowExecutor(flow, **options).run()


def test_node(flow: dict, node_id: str, initial: dict | None = None, **options) -> dict:
    """Run one node with sample data and return its step record.

    A test never runs the other nodes and saves nothing. It is a dry run unless the
    caller says otherwise, so no request is sent and no file is written.
    """
    options.setdefault("dry_run", True)
    options.setdefault("validate", False)
    return WorkflowExecutor(flow, **options).test_node(node_id, initial)
