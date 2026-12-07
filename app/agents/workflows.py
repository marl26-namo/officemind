"""Workflow definitions: step types, validation and per-role templates.

A workflow is JSON so the admin can edit it per agent:

    {"id": "leave_request", "name": "Leave request", "intent": "leave_request",
     "enabled": true, "keywords": [],
     "steps": [{"type": "collect", "fields": ["dates"]},
               {"type": "check_balance"},
               {"type": "approve", "approver": "manager:1", "if_none": "skip"},
               {"type": "record", "action": "deduct_leave"},
               {"type": "notify", "to": "requester", "text": "Leave approved."}]}

Step types
  collect        ask the requester for missing fields (dates, amount, title, target, message)
  check_balance  leave only: reject when days/overlap don't work
  approve        pause until an approver decides; optional "when" threshold
  notify         send text to requester / a person / a role
  forward        deliver the requester's message (and files) to someone
  record         apply an effect when we reach it (deduct_leave, log)

Approver / recipient specs
  manager:N  N levels up the reporting line      role:TEXT   position or department; the
                                                 most senior available holder approves
  employee:ID  a specific person                 requester   the person asking
  top        head of the reporting line          payload_target  who the message named
"""
from __future__ import annotations

import copy
import re
from typing import Any

INTENTS = ("leave_request", "forward_message", "document_approval", "transaction_approval", "custom")
STEP_TYPES = ("collect", "check_balance", "approve", "notify", "forward", "record")
FIELDS = ("dates", "amount", "title", "target", "message")
RECORD_ACTIONS = ("deduct_leave", "log")
OPS = ("gte", "gt", "lte", "lt", "eq")
SPEC_RE = re.compile(r"^(manager:[1-9]\d?|role:.{1,60}|employee:[\w-]{1,40}|requester|top|payload_target)$")


class WorkflowError(ValueError):
    pass


def validate_workflows(workflows: Any) -> list[dict[str, Any]]:
    """Return a cleaned copy or raise WorkflowError with a readable message."""
    if not isinstance(workflows, list):
        raise WorkflowError("Workflows must be a list.")
    seen, out = set(), []
    for wf in workflows:
        if not isinstance(wf, dict):
            raise WorkflowError("Each workflow must be an object.")
        wid = str(wf.get("id", "")).strip()
        if not re.fullmatch(r"[a-z0-9_]{1,40}", wid):
            raise WorkflowError(f"Workflow id '{wid}' must be lowercase letters, digits or _.")
        if wid in seen:
            raise WorkflowError(f"Duplicate workflow id '{wid}'.")
        seen.add(wid)
        intent = wf.get("intent")
        if intent not in INTENTS:
            raise WorkflowError(f"{wid}: intent must be one of {', '.join(INTENTS)}.")
        keywords = [str(k).strip().lower() for k in wf.get("keywords", []) if str(k).strip()]
        if intent == "custom" and not keywords:
            raise WorkflowError(f"{wid}: a custom workflow needs at least one keyword.")
        steps = wf.get("steps")
        if not isinstance(steps, list) or not steps:
            raise WorkflowError(f"{wid}: add at least one step.")
        out.append({"id": wid, "name": str(wf.get("name") or wid)[:60], "intent": intent,
                    "enabled": bool(wf.get("enabled", True)), "keywords": keywords,
                    "steps": [_check_step(wid, i, s) for i, s in enumerate(steps, 1)]})
    return out


def _spec(wid: str, n: int, value: Any, what: str) -> str:
    if not isinstance(value, str) or not SPEC_RE.match(value):
        raise WorkflowError(f"{wid} step {n}: invalid {what} '{value}'.")
    return value


def _check_step(wid: str, n: int, step: Any) -> dict[str, Any]:
    if not isinstance(step, dict) or step.get("type") not in STEP_TYPES:
        raise WorkflowError(f"{wid} step {n}: type must be one of {', '.join(STEP_TYPES)}.")
    kind, out = step["type"], {"type": step["type"]}
    if kind == "collect":
        fields = step.get("fields")
        if not isinstance(fields, list) or not fields or any(f not in FIELDS for f in fields):
            raise WorkflowError(f"{wid} step {n}: fields must be from {', '.join(FIELDS)}.")
        out["fields"] = list(fields)
    elif kind == "approve":
        out["approver"] = _spec(wid, n, step.get("approver"), "approver")
        if out["approver"] == "payload_target":
            raise WorkflowError(f"{wid} step {n}: payload_target can't approve.")
        if step.get("if_none", "stall") not in ("stall", "skip"):
            raise WorkflowError(f"{wid} step {n}: if_none must be stall or skip.")
        out["if_none"] = step.get("if_none", "stall")
        when = step.get("when")
        if when:
            if (not isinstance(when, dict) or when.get("field") not in ("amount", "days")
                    or when.get("op") not in OPS or not isinstance(when.get("value"), (int, float))):
                raise WorkflowError(f"{wid} step {n}: 'when' needs field (amount/days), op and a number.")
            out["when"] = {"field": when["field"], "op": when["op"], "value": when["value"]}
            if when.get("currency"):  # amounts in other currencies don't trigger this step
                out["when"]["currency"] = str(when["currency"]).upper()[:3]
    elif kind == "notify":
        out["to"] = _spec(wid, n, step.get("to"), "recipient")
        out["text"] = str(step.get("text", "")).strip()[:1000]
        if not out["text"]:
            raise WorkflowError(f"{wid} step {n}: notify needs text.")
    elif kind == "forward":
        out["to"] = _spec(wid, n, step.get("to", "payload_target"), "recipient")
    elif kind == "record":
        if step.get("action") not in RECORD_ACTIONS:
            raise WorkflowError(f"{wid} step {n}: action must be one of {', '.join(RECORD_ACTIONS)}.")
        out["action"] = step["action"]
    return out


def when_matches(when: dict[str, Any] | None, payload: dict[str, Any]) -> bool:
    if not when:
        return True
    value = payload.get(when["field"])
    if not isinstance(value, (int, float)):
        return False
    if when.get("currency") and payload.get("currency") != when["currency"]:
        return False
    target = when["value"]
    return {"gte": value >= target, "gt": value > target, "lte": value <= target,
            "lt": value < target, "eq": value == target}[when["op"]]


# ------------------------------------------------------------------ templates
def _leave(extra_notify: list[dict] | None = None) -> dict:
    return {"id": "leave_request", "name": "Leave request", "intent": "leave_request",
            "enabled": True, "keywords": [], "steps": [
                {"type": "collect", "fields": ["dates"]},
                {"type": "check_balance"},
                {"type": "approve", "approver": "manager:1", "if_none": "skip"},
                {"type": "record", "action": "deduct_leave"},
                *(extra_notify or []),
                {"type": "notify", "to": "requester",
                 "text": "{code} approved: {summary}. Enjoy your time off."}]}


def _forward(confirm_with_manager: bool = False) -> dict:
    return {"id": "forward_message", "name": "Forward a message", "intent": "forward_message",
            "enabled": True, "keywords": [], "steps": [
                {"type": "collect", "fields": ["target", "message"]},
                {"type": "forward", "to": "payload_target"},
                {"type": "notify", "to": "requester", "text": "Sent to {target}."}]}


def _document(chain: list[str]) -> dict:
    return {"id": "document_approval", "name": "Document approval", "intent": "document_approval",
            "enabled": True, "keywords": [], "steps": [
                {"type": "collect", "fields": ["title"]},
                *({"type": "approve", "approver": a} for a in chain),
                {"type": "notify", "to": "requester", "text": "{code} approved: {summary}."}]}


def _transaction(finance_over: int = 1000, top_over: int | None = None) -> dict:
    steps: list[dict] = [{"type": "collect", "fields": ["amount"]},
                         {"type": "approve", "approver": "manager:1"},
                         {"type": "approve", "approver": "role:Finance",
                          "when": {"field": "amount", "op": "gte", "value": finance_over},
                          "if_none": "skip"}]
    if top_over:
        steps.append({"type": "approve", "approver": "top",
                      "when": {"field": "amount", "op": "gte", "value": top_over}, "if_none": "skip"})
    steps.append({"type": "notify", "to": "requester", "text": "{code} approved: {summary}."})
    return {"id": "transaction_approval", "name": "Transaction approval",
            "intent": "transaction_approval", "enabled": True, "keywords": [], "steps": steps}


TEMPLATES: dict[str, list[dict]] = {
    "Secretary": [_forward(), _leave(), _document(["manager:1"]), _transaction()],
    "HR": [_leave([{"type": "notify", "to": "role:HR",
                    "text": "FYI: {summary} was approved ({code})."}]),
           _forward(), _document(["manager:1"])],
    "Finance": [_transaction(1000, 10000), _document(["manager:1"]), _leave(), _forward()],
    "Manager": [_leave(), _forward(), _document(["manager:1"]), _transaction(1000, 10000)],
    "Operations": [_leave(), _forward(), _document(["manager:1"]), _transaction()],
    "Designer": [_leave(), _forward(), _document(["manager:1"])],
}
CUSTOM_TEMPLATE = [_forward(), _leave()]


def template_for(role: str) -> list[dict]:
    """A fresh, validated copy of the starter workflows for a role."""
    for name, flows in TEMPLATES.items():
        if name.lower() == role.strip().lower():
            return validate_workflows(copy.deepcopy(flows))
    return validate_workflows(copy.deepcopy(CUSTOM_TEMPLATE))
