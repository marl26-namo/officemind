"""Small helpers shared by the Phase 2 nodes.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ...services.executor import lookup, render
from .base import BaseNode
from .catalog import spec_for

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class NodeInputError(ValueError):
    """The node needs data that the run does not have. The message is shown to a person."""


def text_of(value) -> str:
    """A value shown as text, so it can be compared or formated."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def render_value(value, context) -> str:
    """Fill {{tokens}} in a setting (see :mod:`app.automation.engine.expressions`)."""
    from ..engine.expressions import resolve
    return resolve(value, context.snapshot(), run_id=getattr(context, "run_id", ""),
                   flow_id=getattr(context, "flow_id", ""))


def typed_value(value, context, kind: str = "text"):
    """A setting with its type: text, number, boolean or json."""
    import json as _json

    text = render_value(value, context)
    try:
        if kind == "number":
            return float(text) if "." in text else int(text)
        if kind == "boolean":
            return str(text).strip().lower() in ("1", "true", "yes", "on")
        if kind == "json":
            return _json.loads(text or "null")
    except (TypeError, ValueError):
        pass
    return text


def smart_value(value, context):
    """Rendered text that keeps a natural type: number, boolean, JSON or text."""
    import json as _json

    text = render_value(value, context).strip()
    if not text:
        return ""
    try:
        if text.lower() in ("true", "false"):
            return text.lower() == "true"
        if text.lower() == "null":
            return None
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        if re.fullmatch(r"-?\d+\.\d+", text):
            return float(text)
        if text[:1] in ("{", "[", '"') and text[-1:] in ("}", "]", '"'):
            return _json.loads(text)
    except (TypeError, ValueError):
        pass
    return text


def path_value(data, path: str, default=None):
    """A value by dotted path inside a dict or a list."""
    if not path:
        return data
    value = lookup(data if isinstance(data, dict) else {"value": data}, str(path))
    return default if value is None else value


def as_list(value, name: str = "items") -> list:
    """A list from a value; a single object becomes a list of one."""
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dict):
        return [value]
    if value in (None, ""):
        raise NodeInputError(f"This step needs a list in '{name}', but there is none. "
                             f"Connect a step that makes a list first.")
    return [value]


def list_from(config: dict, context, field: str = "source", name: str = "items") -> list:
    """A list named by a template setting, for example ``{{rows}}``."""
    raw = str(config.get(field) or "").strip()
    if not raw:
        raise NodeInputError(f"Choose the list for this step in '{field}'.")
    data = context.snapshot()
    found = re.fullmatch(r"\{\{\s*([^{}]+?)\s*\}\}", raw)
    value = path_value(data, found.group(1), None) if found else None
    if value is None and not found:
        value = path_value(data, raw, None)          # a plain name, for example "rows"
        if value is None:
            try:
                value = json.loads(render_value(raw, context))
            except ValueError:
                value = None
    return as_list(value, name)


def value_from(config: dict, context, field: str = "source", default=None):
    """A value named by a template setting, without turning it into text."""
    raw = str(config.get(field) or "").strip()
    if not raw:
        return default
    data = context.snapshot()
    found = re.fullmatch(r"\{\{\s*([^{}]+?)\s*\}\}", raw)
    if found:
        value = path_value(data, found.group(1), None)
    else:
        value = path_value(data, raw, None)
        if value is None:
            value = data.get(raw)
    if value is None:
        return render_value(raw, context)
    return value


def json_answer(text: str):
    """The JSON value in an AI answer, even when it is inside a code fence."""
    cleaned = _FENCE.sub("", str(text or "").strip())
    try:
        return json.loads(cleaned)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if 0 <= start < end:
            return json.loads(cleaned[start:end + 1])
        raise NodeInputError("The AI did not answer with JSON. Try again or change the prompt.")


def safe_int(value, default: int, low: int = 0, high: int = 1_000_000) -> int:
    try:
        return max(low, min(high, int(float(str(value).strip()))))
    except (TypeError, ValueError):
        return default


def item_context(item: Any, item_name: str = "item", extra: dict | None = None) -> dict:
    """The data one loop or filter item sees."""
    data = {"item": item, "value": item}
    if isinstance(item, dict):
        data.update(item)
    data[item_name or "item"] = item
    data.update(extra or {})
    return data


class SpecNode(BaseNode):
    """A node whose name, category and input/output definition come from the catalog."""

    def __init__(self, key: str = ""):
        super().__init__(key)
        record = spec_for(self.type)
        if record is not None:
            self.title = record.title
            self.category = record.category
            self.description = record.description
            self.inputs = record.inputs
            self.outputs = record.outputs


__all__ = ["NodeInputError", "SpecNode", "as_list", "item_context", "json_answer",
           "list_from", "path_value", "render_value", "safe_int", "smart_value", "text_of",
           "typed_value", "value_from"]
