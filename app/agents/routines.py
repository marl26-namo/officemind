"""Employee routines: the ordered steps a person follows for one job.

A routine is stored with the employee, for example a secretary's "Write a
meeting document" routine::

    {"id": "rt_ab12cd34", "name": "Write a meeting document", "steps": [
        {"text": "Read the meeting notes and the project files", "kind": "Knowledge"},
        {"text": "Write the minutes in the company format", "kind": "Document"},
        {"text": "Send the minutes to the manager by email", "kind": "Messaging"}]}

How the AI agent uses them:

* ``Knowledge`` and ``Document`` steps need knowledge, so they stay inside the
  AI agent node, as routine sub-steps. The AI reads them and does the work.
* ``Messaging``, ``Payment`` and ``Integration`` steps need an external service,
  so the editor adds them as separate nodes that connect after the AI agent and
  the chain continues.

Plain Python, no Qt.
"""
from __future__ import annotations

import uuid
from typing import Any

KINDS = ("Knowledge", "Document", "Messaging", "Payment", "Integration")
# Steps the AI learns and performs itself (routine sub-nodes of the AI box).
AI_KINDS = ("Knowledge", "Document")
# Steps that run through an integration, payment or messaging node.
NODE_KINDS = ("Messaging", "Payment", "Integration")
KIND_HINTS = {
    "Knowledge": "The AI reads this step and does the work itself",
    "Document": "The AI writes or reads the document itself",
    "Messaging": "Becomes a messaging node after the AI agent",
    "Payment": "Becomes a payment node after the AI agent",
    "Integration": "Becomes an integration node after the AI agent",
}


def new_routine(name: str = "New routine") -> dict:
    return {"id": "rt_" + uuid.uuid4().hex[:8], "name": name, "steps": []}


def _clean_step(step: Any) -> dict | None:
    if not isinstance(step, dict):
        return None
    text = str(step.get("text") or "").strip()[:300]
    if not text:
        return None
    kind = str(step.get("kind") or "Knowledge").strip()
    if kind not in KINDS:
        kind = "Knowledge"
    return {"text": text, "kind": kind}


def normalize_routines(value: Any) -> list[dict]:
    """A clean list of routines from saved or hand-entered data."""
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return []
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for raw in value:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:60]
        steps = [s for s in (_clean_step(x) for x in raw.get("steps") or []) if s]
        if not name and not steps:
            continue
        rid = str(raw.get("id") or "").strip() or "rt_" + uuid.uuid4().hex[:8]
        if rid in seen:
            rid = "rt_" + uuid.uuid4().hex[:8]
        seen.add(rid)
        out.append({"id": rid, "name": name or "Routine", "steps": steps})
    return out


def routine_steps(routines: list[dict]) -> list[dict]:
    """Every step with the routine name added, in the order the person does them."""
    out = []
    for routine in routines or []:
        for step in routine.get("steps", []):
            if step.get("kind") in AI_KINDS:
                out.append({"text": step["text"], "kind": step["kind"],
                            "routine": routine.get("name", "")})
    return out


def ai_routines(routines: list[dict]) -> list[dict]:
    """Only the steps the AI itself must understand."""
    out = []
    for routine in routines or []:
        steps = [{"text": s["text"], "kind": s["kind"]} for s in routine.get("steps", [])
                 if s.get("kind") in AI_KINDS]
        if steps:
            out.append({"id": routine.get("id", ""), "name": routine.get("name", "Routine"),
                        "steps": steps})
    return out


def external_steps(routines: list[dict]) -> list[dict]:
    """Steps that need messaging, payment or another integration node."""
    out = []
    for routine in routines or []:
        for step in routine.get("steps", []):
            if step.get("kind") in NODE_KINDS:
                out.append({"text": step["text"], "kind": step["kind"],
                            "routine": routine.get("name", "")})
    return out


def describe(routines: list[dict]) -> str:
    """Short text for cards and lists."""
    if not routines:
        return "no routines"
    names = ", ".join(r.get("name", "Routine") for r in routines[:2])
    more = f" +{len(routines) - 2}" if len(routines) > 2 else ""
    return f"{len(routines)} routine(s): {names}{more}"
