"""Flow control nodes: switch, merge, filter, loop, wait, compare, stop and fallback.

They read one value or one list and hand back a standard result. No AI, no network.
Plain Python, no Qt.
"""
from __future__ import annotations

import time
from datetime import datetime

from ....services.executor import _cmp, evaluate, render
from ..base import NodeResult
from ..common import (NodeInputError, SpecNode, as_list, item_context, list_from,
                      path_value, render_value, safe_int, smart_value)


class SwitchNode(SpecNode):
    """Three routes: case 1, case 2 and else."""

    type = "switch"
    profile = "switch"
    category = "logic"

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        if not any(str(c.get("value") or "").strip() for c in config.get("cases") or []):
            return ["Add at least one case value."]
        return []

    def execute(self, node, config, context, runtime):
        value = render_value(config.get("value") or "", context).strip()
        cases = [c for c in config.get("cases") or [] if str(c.get("value") or "").strip()]
        for index, case in enumerate(cases[:2]):
            wanted = render_value(case.get("value") or "", context).strip()
            if value == wanted:
                return NodeResult(output={"value": value, "matched": wanted},
                                  port=index, note=f"Case {index + 1} matched.")
        return NodeResult(output={"value": value, "matched": ""}, port=2, note="No case matched.")


class MergeNode(SpecNode):
    """Join the branches that ran before this step."""

    type = "merge"
    profile = "merge"
    category = "logic"

    def execute(self, node, config, context, runtime):
        data = context.snapshot()
        mode = str(config.get("mode") or "Append lists")
        if str(config.get("source") or "").strip():
            value = path_value(data, str(config.get("source")).strip().strip("{} "), None)
            found = [value] if value is not None else []
        else:
            found = list(data.values())
        if mode == "Merge fields":
            merged: dict = {}
            for item in found:
                if isinstance(item, dict):
                    merged.update(item)
                elif isinstance(item, list):
                    for entry in item:
                        if isinstance(entry, dict):
                            merged.update(entry)
            output = {config.get("save_as") or "items": merged}
            return NodeResult(output=output, note=f"Merged {len(merged)} field(s).")
        if mode == "Keep first":
            value = next((v for v in found if v not in (None, "", [], {})), None)
            return NodeResult(output={config.get("save_as") or "items": value},
                              note="Kept the first value.")
        items: list = []
        for item in found:
            if isinstance(item, list):
                items.extend(item)
        return NodeResult(output={config.get("save_as") or "items": items},
                          note=f"Joined {len(items)} item(s).")


class FilterNode(SpecNode):
    """Keep the list items that match the conditions."""

    type = "filter"
    profile = "filter"
    category = "logic"

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        if not str(config.get("source") or "").strip():
            return ["Choose the list to filter."]
        if not any(str(r.get("left") or "").strip() for r in config.get("rules") or []):
            return ["Add at least one condition."]
        return []

    def execute(self, node, config, context, runtime):
        items = list_from(config, context, "source", "items")
        rules = {"combine": config.get("combine") or "AND",
                 "rules": [r for r in config.get("rules") or [] if str(r.get("left") or "").strip()]}
        item_name = str(config.get("item_name") or "item")
        kept = []
        for item in items:
            data = item_context(item, item_name, context.snapshot())
            if evaluate(rules, data):
                kept.append(item)
        return NodeResult(output={config.get("save_as") or "items": kept},
                          note=f"Kept {len(kept)} of {len(items)} item(s).")


class LoopNode(SpecNode):
    """Run the steps after this node once for every item in a list.

    The engine asks for :meth:`fan_out` and makes one child scope per item. The steps
    after the loop run once per item, with ``{{item}}`` set. The loop's second output
    (the *done* port) runs once, after every item, with the list of results.
    """

    type = "loop"
    profile = "loop"
    category = "logic"

    def execute(self, node, config, context, runtime):
        items = list_from(config, context, "source", "items")
        most = safe_int(config.get("limit", 1000), 1000, 1, 100_000)
        item_name = str(config.get("item_name") or "item")
        operations = [op for op in config.get("operations") or [] if str(op.get("field") or "").strip()]
        result = []
        for item in items[:most]:
            data = item_context(item, item_name, context.snapshot())
            if isinstance(item, dict):
                changed = dict(item)
            else:
                changed = {"value": item}
            for op in operations:
                changed[str(op["field"])] = smart_value(op.get("value") or "", _FakeContext(data))
            result.append(changed)
        note = f"Changed {len(result)} item(s)."
        if len(items) > most:
            note += f" The limit stopped {len(items) - most} item(s)."
        return NodeResult(output={config.get("save_as") or "items": result}, note=note)

    def fan_out(self, node: dict, config: dict, context, runtime) -> list:
        """One context per item, each with ``item`` and the item's fields set."""
        items = list_from(config, context, "source", "items")
        most = safe_int(config.get("limit", 1000), 1000, 1, 100_000)
        item_name = str(config.get("item_name") or "item")
        operations = [op for op in config.get("operations") or [] if str(op.get("field") or "").strip()]
        out = []
        for item in items[:most]:
            data = item_context(item, item_name, context.snapshot())
            if isinstance(item, dict):
                changed = dict(item)
            else:
                changed = {"value": item}
            for op in operations:
                changed[str(op["field"])] = smart_value(op.get("value") or "", _FakeContext(data))
            values = {item_name: changed, "item": changed, "value": changed}
            if isinstance(changed, dict):
                values.update(changed)
            out.append(context.child(values, node_id=node.get("id", "")))
        return out


class _FakeContext:
    """A tiny context for the template renderer inside a loop item."""

    def __init__(self, data: dict):
        self._data = data

    def snapshot(self) -> dict:
        return self._data


class WaitNode(SpecNode):
    """Pause the run for a number of seconds, or until a date and time."""

    type = "wait"
    profile = "wait"
    category = "logic"

    def execute(self, node, config, context, runtime):
        seconds = safe_int(config.get("seconds", 5), 5, 0, 300)
        until = render_value(config.get("until") or "", context).strip()
        reason = render_value(config.get("reason") or "", context).strip()
        if until:
            try:
                moment = datetime.fromisoformat(until.replace("Z", "+00:00"))
            except ValueError:
                return NodeResult("error", note=f"'{until}' is not a date and time. "
                                                "Use 2026-12-31T09:00.")
            now = datetime.now(moment.tzinfo) if moment.tzinfo else datetime.now()
            seconds = max(0, min(86_400, int((moment - now).total_seconds())))
            note = f"Waited until {until}." + (f" {reason}" if reason else "")
            if getattr(runtime, "dry_run", True):
                return NodeResult(note=f"Test run: would wait until {until}.")
            time.sleep(seconds)
            return NodeResult(note=note)
        note = f"Waited {seconds} second(s)." + (f" {reason}" if reason else "")
        if getattr(runtime, "dry_run", True):
            return NodeResult(note=f"Test run: would wait {seconds} second(s).")
        time.sleep(seconds)
        return NodeResult(note=note)


class CompareNode(SpecNode):
    """Compare two values and save true or false."""

    type = "compare"
    profile = "compare"
    category = "logic"

    def execute(self, node, config, context, runtime):
        left = render_value(config.get("left") or "", context)
        right = render_value(config.get("right") or "", context)
        result = bool(_cmp(left, str(config.get("op") or "equals"), right))
        name = config.get("save_as") or "comparison"
        return NodeResult(output={name: result, "left": left, "right": right},
                          note=f"{left!r} {config.get('op') or 'equals'} {right!r} is {result}.")


class StopNode(SpecNode):
    """End the whole run here."""

    type = "stop"
    profile = "stop"
    category = "logic"

    def execute(self, node, config, context, runtime):
        message = render_value(config.get("message") or "", context).strip()
        failed = str(config.get("status") or "success") == "error"
        return NodeResult(status="error" if failed else "success",
                          output={}, note=message or ("Stopped with an error." if failed
                                                      else "Stopped the workflow."),
                          stop_run=True)


class ErrorHandlerNode(SpecNode):
    """Give later steps fallback values after a failure."""

    type = "error_handler"
    profile = "error_handler"
    category = "logic"

    def execute(self, node, config, context, runtime):
        output = {}
        for row in config.get("fallback") or []:
            name = str(row.get("name") or "").strip()
            if name:
                output[name] = smart_value(row.get("value") or "", context)
        message = render_value(config.get("message") or "", context).strip()
        note = message or "Fallback values are ready."
        if output:
            note += f" Set {len(output)} fallback value(s)."
        return NodeResult(output=output, note=note)


__all__ = ["CompareNode", "ErrorHandlerNode", "FilterNode", "LoopNode", "MergeNode",
           "StopNode", "SwitchNode", "WaitNode"]
