"""Dynamic values in a workflow: ``{{ ... }}`` expressions.

A node setting can read the run data with a short expression:

=====================  =========================================================
expression             meaning
=====================  =========================================================
``{{customer.name}}``  a value from the run data (the same as before)
``{{$json.name}}``     the same value, written the n8n way
``{{$vars.total}}``    a workflow variable (Set variables)
``{{$node["Get rows"].id}}``  the output of an earlier node by its name or id
``{{$item.name}}``     the current item inside a loop
``{{$now}}``           the date and time now (ISO 8601)
``{{$today}}``         today's date (``YYYY-MM-DD``)
``{{$run.id}}``        the id of this run
``{{$flow.id}}``       the id of this workflow
=====================  =========================================================

A whole text that is one expression keeps the type of the value (a number stays a
number, a list stays a list). Text with more around it becomes text.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from ...services.executor import lookup

_TOKEN = re.compile(r"\{\{\s*(.+?)\s*\}\}", re.S)
_NODE = re.compile(r"""^\$node(?:\[['"](.+?)['"]\]|\.([A-Za-z0-9_ -]+))(.*)$""", re.S)
_PATH = re.compile(r"""(?:\[['"](.+?)['"]\]|\.([A-Za-z0-9_ -]+))""")


class ExpressionError(ValueError):
    """An expression cannot be read."""


def _path(value, path: str):
    """Follow ``a.b[0].c`` into a value. Missing parts give ``None``."""
    if not path:
        return value
    for found in re.finditer(r"[^.\[\]]+|\[(\d+)\]", path):
        part = found.group(0)
        if part.startswith("["):
            part = found.group(1) or ""
        if part == "":
            continue
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, (list, tuple)):
            try:
                value = value[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
        if value is None:
            return None
    return value


def _node_output(data: dict, name: str):
    """The output of an earlier node, by node id or by node name."""
    if name in data:
        return data[name]
    for key, value in data.items():
        if isinstance(value, dict) and str(value.get("name") or "") == name:
            return value
    return None


def evaluate(expression: str, data: dict, *, run_id: str = "", flow_id: str = "",
             item=None):
    """The value of one expression (without the braces)."""
    text = str(expression or "").strip()
    if not text:
        return None
    if text in ("$now", "$now.iso"):
        return datetime.now().isoformat(timespec="seconds")
    if text == "$today":
        return date.today().isoformat()
    if text in ("$run.id", "$run_id"):
        return run_id
    if text in ("$flow.id", "$flow_id"):
        return flow_id
    if text.startswith("$item"):
        base = item if item is not None else data.get("item")
        rest = text[5:]
        return _path(base, rest.lstrip(".").replace("[", ".").replace("]", "")) \
            if rest else base
    if text.startswith("$vars"):
        rest = text[5:]
        return _path(data.get("vars") or {}, rest.lstrip("."))
    if text.startswith("$json"):
        rest = text[5:]
        return _path(data, rest.lstrip("."))
    found = _NODE.match(text)
    if found:
        name = found.group(1) or found.group(2) or ""
        output = _node_output(data, name.strip())
        rest = found.group(3) or ""
        path = "".join(m.group(1) or m.group(2) or "" for m in _PATH.finditer(rest))
        return _path(output, path)
    return lookup(data, text)


def resolve(text, data: dict, *, run_id: str = "", flow_id: str = "", item=None):
    """Fill every ``{{expression}}`` in ``text``.

    One expression alone keeps the value's type. Mixed text becomes text. A missing
    value becomes an empty string, so a message never shows ``None``.
    """
    if not isinstance(text, str):
        return text
    matches = list(_TOKEN.finditer(text))
    if not matches:
        return text
    if len(matches) == 1 and matches[0].span() == (0, len(text)):
        value = evaluate(matches[0].group(1), data, run_id=run_id, flow_id=flow_id,
                         item=item)
        return "" if value is None else value

    def replace(match):
        value = evaluate(match.group(1), data, run_id=run_id, flow_id=flow_id, item=item)
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, (dict, list, tuple)):
            try:
                return json.dumps(value, ensure_ascii=False)
            except (TypeError, ValueError):
                return str(value)
        return str(value)

    return _TOKEN.sub(replace, text)


def render_value(text, context):
    """Resolve an expression against an :class:`ExecutionContext`."""
    return resolve(text, context.snapshot(), run_id=getattr(context, "run_id", ""),
                   flow_id=getattr(context, "flow_id", ""))
