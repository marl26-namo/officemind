"""Run a small Python step inside a workflow.

The code sees the incoming data as ``items`` and returns the data for the next step::

    total = sum(row["amount"] for row in items.get("rows", []))
    return {"total": total}

The code runs in this process with a small set of built-ins. This is a guard against
accidents, not a security barrier: only use code a person you trust has written.

Plain Python, no Qt.
"""
from __future__ import annotations

import builtins
import datetime
import decimal
import json
import math
import re

from ..base import BaseNode, NodeResult

_ALLOWED_BUILTINS = (
    "abs", "all", "any", "bool", "dict", "enumerate", "Exception", "filter", "float",
    "int", "len", "list", "map", "max", "min", "range", "round", "set", "sorted",
    "str", "sum", "tuple", "ValueError", "zip",
)


class CodeError(ValueError):
    """The code step itself is wrong (bad language, empty source, syntax error)."""


def _safe_builtins() -> dict:
    return {name: getattr(builtins, name) for name in _ALLOWED_BUILTINS}


def _function(source: str) -> str:
    """Put the person's code inside a function, so ``return`` works at its top level."""
    lines = str(source or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body = "\n".join("    " + line if line.strip() else "" for line in lines)
    return "def __om_main(items):\n" + (body or "    return None") + "\n"


class CodeNode(BaseNode):
    """A code step, configured with its language and source."""

    type = "code"
    profile = "code"
    category = "logic"

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        problems = []
        language = str(config.get("language") or "Python")
        if not language.lower().startswith("python"):
            problems.append(f"{language} is not supported yet. Choose Python.")
        if not str(config.get("source") or "").strip():
            problems.append("Write the code to run.")
        return problems

    def execute(self, node: dict, config: dict, context, runtime) -> NodeResult:
        source = str(config.get("source") or "")
        if not source.strip():
            raise CodeError("Write the code to run.")
        namespace = {
            "__builtins__": _safe_builtins(),
            "json": json, "re": re, "math": math, "datetime": datetime,
            "decimal": decimal,
        }
        try:
            code = compile(_function(source), "<workflow code>", "exec")
        except SyntaxError as exc:
            raise CodeError(f"The code has a syntax error on line {exc.lineno}: {exc.msg}") from exc
        try:
            exec(code, namespace)                            # noqa: S102 - guarded by design
            result = namespace["__om_main"](context.snapshot())
        except Exception as exc:                            # noqa: BLE001 - shown on the step
            raise RuntimeError(f"The code step failed: {exc}") from exc
        if result is None:
            return NodeResult(output=context.snapshot(),
                              note="The code returned nothing, so the input was passed on.")
        if not isinstance(result, (dict, list, str, int, float, bool)):
            raise RuntimeError("The code must return data, a list of data or text.")
        return NodeResult(output=result, note="The code ran.")
