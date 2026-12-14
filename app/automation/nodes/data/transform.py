"""Data transformation nodes: variables, fields, maps, JSON, lists, dates and text.

Every node returns a standard result. A bad setting or missing data raises a short,
readable error; the engine puts it on the step. Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from ..base import NodeResult
from ..common import (NodeInputError, SpecNode, as_list, json_answer, list_from,
                      path_value, render_value, safe_int, smart_value, text_of,
                      typed_value, value_from)

_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y",
                 "%d/%m/%Y %H:%M", "%d %b %Y", "%d %B %Y")


def _parse_datetime(text) -> datetime:
    raw = str(text or "").strip()
    if not raw:
        raise NodeInputError("Enter a date, for example 2026-12-11.")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        pass
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, pattern)
        except ValueError:
            continue
    raise NodeInputError(f"'{raw}' is not a date. Use an ISO date, for example 2026-12-11.")


class SetVariablesNode(SpecNode):
    type = "set_variables"
    profile = "set_variables"
    category = "data"

    def validate(self, config, node=None):
        return [] if any(str(r.get("name") or "").strip()
                         for r in config.get("variables") or []) else ["Add at least one variable."]

    def execute(self, node, config, context, runtime):
        output = {}
        for row in config.get("variables") or []:
            name = str(row.get("name") or "").strip()
            if name:
                output[name] = smart_value(row.get("value") or "", context)
        # Also keep them together, so {{$vars.name}} works in every later step.
        existing = context.get("vars", {})
        output["vars"] = {**(existing if isinstance(existing, dict) else {}), **output}
        return NodeResult(output=output, note=f"Set {len(output) - 1} variable(s).")


class EditFieldsNode(SpecNode):
    type = "edit_fields"
    profile = "edit_fields"
    category = "data"

    def validate(self, config, node=None):
        return [] if any(str(r.get("name") or "").strip()
                         for r in config.get("fields") or []) else ["Add at least one field."]

    def execute(self, node, config, context, runtime):
        output = {}
        for row in config.get("fields") or []:
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            kind = str(row.get("type") or "text")
            output[name] = typed_value(row.get("value") or "", context, kind)
        return NodeResult(output=output, note=f"Edited {len(output)} field(s).")


class MapDataNode(SpecNode):
    type = "map_data"
    profile = "map_data"
    category = "data"

    def execute(self, node, config, context, runtime):
        source = value_from(config, context, "source", None)
        single = isinstance(source, dict)
        items = [source] if single else as_list(source, "items")
        mapping = [(str(m.get("from") or "").strip(), str(m.get("to") or "").strip())
                   for m in config.get("mapping") or [] if str(m.get("to") or "").strip()]
        keep = bool(config.get("keep_others"))
        mapped = []
        for item in items:
            out = dict(item) if keep and isinstance(item, dict) else {}
            for old, new in mapping:
                out[new] = path_value(item, old) if old else item
            mapped.append(out)
        value = mapped[0] if single else mapped
        return NodeResult(output={config.get("save_as") or "mapped": value},
                          note=f"Mapped {len(mapped)} item(s).")


class ConvertJsonNode(SpecNode):
    type = "convert_json"
    profile = "convert_json"
    category = "data"

    def execute(self, node, config, context, runtime):
        source = value_from(config, context, "source", None)
        mode = str(config.get("mode") or "parse")
        if mode == "parse":
            if isinstance(source, (dict, list)):
                value = source
            else:
                raw = text_of(source).strip()
                if not raw:
                    raise NodeInputError("There is no JSON text to read. Choose a value first.")
                try:
                    value = json.loads(raw)
                except ValueError as exc:
                    raise NodeInputError(f"The text is not valid JSON: {exc}.") from None
        else:
            indent = 2 if config.get("pretty", True) else None
            try:
                value = json.dumps(source, indent=indent, ensure_ascii=False, default=str)
            except (TypeError, ValueError) as exc:
                raise NodeInputError(f"This value cannot be written as JSON: {exc}.") from None
        return NodeResult(output={config.get("save_as") or "data": value},
                          note="JSON parsed." if mode == "parse" else "JSON text made.")


class AggregateNode(SpecNode):
    type = "aggregate"
    profile = "aggregate"
    category = "data"

    def execute(self, node, config, context, runtime):
        items = list_from(config, context, "source", "items")
        operation = str(config.get("operation") or "Count")
        field = str(config.get("field") or "").strip()
        values = [path_value(item, field) for item in items] if field else []
        numbers = []
        for value in values:
            try:
                numbers.append(float(value))
            except (TypeError, ValueError):
                continue
        if operation in ("Sum", "Average", "Minimum", "Maximum") and not field:
            raise NodeInputError(f"Choose the field to use for '{operation}'.")
        if operation == "Count":
            result = len(items)
        elif operation == "Sum":
            result = sum(numbers)
            result = int(result) if float(result).is_integer() else result
        elif operation == "Average":
            result = round(sum(numbers) / len(numbers), 4) if numbers else 0
        elif operation == "Minimum":
            result = min(numbers) if numbers else None
        elif operation == "Maximum":
            result = max(numbers) if numbers else None
        elif operation == "Collect":
            result = values
        elif operation == "Unique":
            result = list(dict.fromkeys(text_of(v) for v in values if v not in (None, "")))
        elif operation == "Join":
            result = str(config.get("separator") or ", ").join(
                text_of(v) for v in values if v not in (None, ""))
        else:
            raise NodeInputError(f"'{operation}' is not an aggregate operation.")
        return NodeResult(output={config.get("save_as") or "summary": result},
                          note=f"{operation} of {len(items)} item(s).")


class SplitDataNode(SpecNode):
    type = "split_data"
    profile = "split_data"
    category = "data"

    def execute(self, node, config, context, runtime):
        source = value_from(config, context, "source", None)
        mode = str(config.get("mode") or "chunks")
        if mode == "separator":
            parts = [p.strip() for p in text_of(source).split(str(config.get("separator") or ","))]
            parts = [p for p in parts if p]
        else:
            items = as_list(source, "items")
            if mode == "field":
                field = str(config.get("field") or "").strip()
                if not field:
                    raise NodeInputError("Choose the field to group the list by.")
                groups: dict = {}
                for item in items:
                    groups.setdefault(text_of(path_value(item, field)), []).append(item)
                parts = list(groups.values())
            else:
                size = safe_int(config.get("size", 10), 10, 1, 10_000)
                parts = [items[i:i + size] for i in range(0, len(items), size)]
        return NodeResult(output={config.get("save_as") or "items": parts},
                          note=f"Split into {len(parts)} part(s).")


class DateTimeNode(SpecNode):
    type = "date_time"
    profile = "date_time"
    category = "data"

    def execute(self, node, config, context, runtime):
        mode = str(config.get("mode") or "format")
        if mode == "now":
            moment = datetime.now()
        else:
            source = value_from(config, context, "source", "")
            moment = _parse_datetime(source)
        amount = safe_int(config.get("amount", 0), 0, -100_000, 100_000)
        unit = str(config.get("unit") or "days")
        if mode == "add":
            if unit == "days":
                moment = moment + timedelta(days=amount)
            elif unit == "hours":
                moment = moment + timedelta(hours=amount)
            elif unit == "minutes":
                moment = moment + timedelta(minutes=amount)
            else:
                moment = moment + timedelta(seconds=amount)
        elif mode == "difference":
            other_text = render_value(config.get("other") or "", context).strip()
            other = _parse_datetime(other_text) if other_text else datetime.now()
            delta = other - moment
            seconds = delta.total_seconds()
            value = {"days": seconds / 86400, "hours": seconds / 3600,
                     "minutes": seconds / 60, "seconds": seconds}[unit]
            value = int(value) if float(value).is_integer() else round(value, 4)
            return NodeResult(output={config.get("save_as") or "date": value},
                              note=f"Difference: {value} {unit}.")
        elif mode == "part":
            part = str(config.get("part") or "day")
            value = {"year": moment.year, "month": moment.month, "day": moment.day,
                     "hour": moment.hour, "minute": moment.minute,
                     "weekday": moment.strftime("%A")}.get(part, moment.isoformat())
            return NodeResult(output={config.get("save_as") or "date": value},
                              note=f"{part.title()}: {value}.")
        pattern = str(config.get("format") or "%Y-%m-%d")
        try:
            text = moment.strftime(pattern)
        except ValueError as exc:
            raise NodeInputError(f"The date format is not valid: {exc}.") from None
        return NodeResult(output={config.get("save_as") or "date":
                                  {"text": text, "iso": moment.isoformat()}},
                          note=f"Date: {text}.")


class TextNode(SpecNode):
    type = "text"
    profile = "text"
    category = "data"

    def execute(self, node, config, context, runtime):
        source = value_from(config, context, "source", "")
        value = text_of(source)
        mode = str(config.get("mode") or "Trim")
        extra = {}
        if mode == "Uppercase":
            value = value.upper()
        elif mode == "Lowercase":
            value = value.lower()
        elif mode == "Trim":
            value = value.strip()
        elif mode == "Replace":
            find = render_value(config.get("find") or "", context)
            if not find:
                raise NodeInputError("Enter the text to replace.")
            value = value.replace(find, render_value(config.get("replace") or "", context))
            extra["changed"] = True
        elif mode == "Extract with pattern":
            pattern = str(config.get("pattern") or "").strip()
            if not pattern:
                raise NodeInputError("Enter a regular expression to extract.")
            try:
                found = re.search(pattern, value)
            except re.error as exc:
                raise NodeInputError(f"The pattern is not valid: {exc}.") from None
            value = found.group(0) if found else ""
            extra["found"] = bool(found)
        elif mode == "Split":
            value = [p for p in value.split(str(config.get("separator") or ",")) if p]
        elif mode == "Join":
            value = str(config.get("separator") or ",").join(
                text_of(v) for v in as_list(source, "text"))
        elif mode == "Length":
            extra["length"] = len(value)
        elif mode == "Slug":
            value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "item"
        else:
            raise NodeInputError(f"'{mode}' is not a text action.")
        return NodeResult(output={config.get("save_as") or "text": value, **extra},
                          note=f"{mode} done.")


__all__ = ["AggregateNode", "ConvertJsonNode", "DateTimeNode", "EditFieldsNode",
           "MapDataNode", "SetVariablesNode", "SplitDataNode", "TextNode"]
