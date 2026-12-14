"""Phase 6: monitoring and debugging.

``errors``   turns a raw integration error into a short, useful sentence.
``history``  lists runs, opens one, reads its steps and logs, retries or stops it.

The Executions screen in ``app/ui/pages/runs.py`` uses this package.

Plain Python, no Qt.
"""
from __future__ import annotations

from . import errors
from .history import ExecutionHistory

__all__ = ["ExecutionHistory", "errors", "test_node"]


def test_node(flow: dict, node_id: str, initial: dict | None = None, **services) -> dict:
    """Run one node with sample data and a readable error.

    This is the detail behind the *Test this step* button. It never runs the other
    nodes, saves no run, and sends no request unless ``dry_run=False`` is given.
    """
    from .. import test_node as run_node

    services.setdefault("dry_run", True)
    try:
        step = run_node(flow, node_id, initial or {}, **services)
    except Exception as exc:                       # noqa: BLE001 - shown to the person
        error = errors.explain(str(exc))
        return {"node_id": node_id, "status": "error", "input": initial or {},
                "output": None, "note": str(exc), "duration_ms": 0,
                "error": error, "error_text": errors.sentence(error) or str(exc)}
    error = errors.explain(step) if str(step.get("status")) == "error" else {}
    return {**step, "error": error,
            "error_text": errors.sentence(error),
            "input_text": _text(step.get("input")),
            "output_text": _text(step.get("output"))}


def _text(value) -> str:
    import json
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        return str(value)
