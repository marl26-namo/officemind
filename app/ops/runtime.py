"""End-to-end path: request -> AI plan -> proposal -> native authorization -> execute.

The AI runtime reads the instruction and the connector catalog, and returns a strict
JSON plan. It never receives a secret and never approves anything. The action engine
then prepares the exact operation, the OfficeMindSign gateway opens the integrated
system's own sign-in or approval step, and the connector call plus result check finish
the flow.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re

from .actions import ParseError, parse_request
from .base import OpsError
from .connectors import ConnectorError, spec_for_kind

_PLAN_PROMPT = """You prepare one operation for OfficeMind.

Return JSON only, with these keys:
  connector_id  one id from the list below
  operation     one declared operation of that connector
  record        the business record to act on, or ""
  payload       an object with the exact fields the operation needs
  expectations  an object with "status" and/or "fields" to check the answer, or {{}}
  reason        one short sentence

Never include a password, token, key or other credential in the payload.
Never invent a connector or an operation. If the request is unclear, return
{{"error": "what is missing"}}.

Request:
{request}

Connectors:
{catalog}
"""


def _catalog(connectors: list[dict]) -> str:
    rows = []
    for connector in connectors:
        try:
            spec = spec_for_kind(connector.get("kind", ""))
        except ConnectorError:
            continue
        rows.append({"id": connector["id"], "name": connector["name"],
                     "operations": [{"operation": c.operation, "access": c.access,
                                     "name": c.name} for c in spec.capabilities]})
    return json.dumps(rows, indent=2)


def _json_object(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ParseError("The AI did not return a plan.")
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError as exc:
        raise ParseError("The AI plan is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ParseError("The AI plan is not an object.")
    return data


def plan_request(text: str, connectors: list[dict], generate=None) -> dict:
    """Turn a request into a validated plan, using the AI when one is supplied."""
    if generate is None:
        return parse_request(text, connectors)
    data = _json_object(generate(_PLAN_PROMPT.format(request=text[:2000],
                                                    catalog=_catalog(connectors))))
    if data.get("error"):
        raise ParseError(str(data["error"]))
    connector = next((c for c in connectors if c.get("id") == data.get("connector_id")), None)
    if connector is None:
        raise ParseError("The AI named a connector that is not set up.")
    operation = str(data.get("operation") or "")
    try:
        capability = spec_for_kind(connector.get("kind", "")).capability(operation)
    except ConnectorError as exc:
        raise ParseError(str(exc)) from exc
    if capability is None:
        raise ParseError(f"{connector.get('name')} does not declare '{operation}'.")
    payload = data.get("payload")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ParseError("The plan payload must be an object.")
    expectations = data.get("expectations") or {}
    if not isinstance(expectations, dict):
        expectations = {}
    return {
        "connector_id": connector["id"], "target_system": connector["name"],
        "operation": operation, "access": capability.access,
        "record": str(data.get("record") or "")[:200], "payload": payload,
        "expectations": expectations, "reason": str(data.get("reason") or "")[:500],
        "context": {"source_text": text[:500], "planned_by": "ai"},
        "confidence": "medium",
    }


class OperationsRuntime:
    """Connect an AI runtime, the connector registry and the action engine."""

    def __init__(self, engine, generate=None):
        self.engine, self.generate = engine, generate

    def handle(self, text: str, *, employee_id: str, context: dict | None = None,
               plan: dict | None = None, confirmed: bool = False) -> dict:
        """Read, prepare and, for a read, execute. A write stops for native authorization."""
        connectors = self.engine.registry.list()
        chosen = plan or plan_request(text, connectors, self.generate)
        proposal = self.engine.prepare(
            connector_id=chosen["connector_id"], operation=chosen["operation"],
            payload=chosen["payload"], requested_by=employee_id,
            record=chosen.get("record", ""),
            context={**(context or {}), **(chosen.get("context") or {})},
            source="ai" if self.generate else "text",
            reason=chosen.get("reason", ""),
            expectations=chosen.get("expectations") or None)
        if proposal["status"] == "rejected":
            return {"status": "rejected", "proposal": proposal,
                    "message": proposal.get("error", "Policy blocked this operation.")}
        if proposal["status"] == "awaiting_authorization":
            return {"status": "awaiting_native_authorization", "proposal": proposal,
                    "interaction": proposal.get("interaction") or {},
                    "message": "The employee must authorize this operation in "
                               f"{proposal['target_system']}."}
        proposal = self.engine.execute(proposal["id"])
        return {"status": proposal["status"], "proposal": proposal}

    def finish(self, proposal_id: str, reference: str, employee_id: str = "") -> dict:
        """Record the native system's authorization, then execute and verify."""
        self.engine.authorize(proposal_id, reference, employee_id=employee_id)
        return self.engine.execute(proposal_id)


__all__ = ["OperationsRuntime", "ParseError", "plan_request"]
