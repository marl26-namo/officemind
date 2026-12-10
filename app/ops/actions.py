"""Universal action engine: request -> proposal -> approval -> execution -> verification.

The stages are deliberately separate:

``read``        gather context from the system of record; nothing changes
``prepare``     build the exact target system, record, operation and payload
``authorize``   the native system's own authorization, reached through OfficeMindSign and
                bound to the payload hash
``execute``     call the connector once, only if the payload is still identical
``verify``      check the answer matches what the operation promised, and keep evidence

Nothing in this module writes a business record into OfficeMind. A proposal is an
intent; the execution result is evidence of what the other system answered.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

from .base import OpsError, SecretInPayload, assert_no_secrets, canonical, digest, iso, now, redact
from .connectors import CapabilityDenied, ConnectorRegistry, VerificationFailed, spec_for_kind
from .policies import AuditLog, OfflineQueue, PolicyEngine
from .sign import SignatureRejected
from .store import DraftStore, OpsStore, new_id

PROPOSAL_STATUSES = ("prepared", "awaiting_authorization", "authorized", "executed",
                     "failed", "rejected", "expired")

READ_VERBS = ("read", "get", "list", "check", "fetch", "show", "query", "status", "view")
WRITE_VERBS = ("create", "update", "send", "pay", "post", "submit", "delete", "write",
               "add", "record", "transfer", "collect", "approve")
_FIELD = re.compile(r"([A-Za-z_][\w.\-]{0,40})\s*[=:]\s*(\"[^\"]*\"|'[^']*'|[^,;]+)")
_RECORD = re.compile(r"\brecord\s+(?:named\s+)?[\"']?([^\"',;]+)", re.I)


class ParseError(OpsError):
    """A free-text request could not be turned into a structured operation."""


class ProposalError(OpsError):
    pass


def parse_request(text: str, connectors: list[dict]) -> dict:
    """Best-effort reading of a short instruction, such as
    ``"read invoices in Sage where customer=Acme"``.

    A UI or another service should send explicit fields instead. This helper never
    guesses silently: it raises when the system, the action or the operation is unclear.
    """
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        raise ParseError("Enter what you want to do.")
    found = next((c for c in connectors
                  if c.get("name", "").casefold() in low or c.get("id") == raw), None)
    if found is None:
        names = ", ".join(c.get("name", "") for c in connectors) or "none configured"
        raise ParseError(f"Name the system to use. Known connectors: {names}.")
    words = re.findall(r"[a-z]+", low)
    verb = next((w for w in words if w in READ_VERBS or w in WRITE_VERBS), "")
    if not verb:
        raise ParseError("Start with an action such as read, list, send or create.")
    access = "read" if verb in READ_VERBS else "write"
    fields = {}
    for key, value in _FIELD.findall(raw):
        key = key.strip().lower().replace(" ", "_")
        if key in ("operation", "record"):
            continue
        fields[key] = value.strip().strip("\"'")
    record = ""
    match = _RECORD.search(raw)
    if match:
        record = match.group(1).strip()
    operation = ""
    explicit = _FIELD.search(raw)
    for key, value in _FIELD.findall(raw):
        if key.strip().lower() == "operation":
            operation = value.strip().strip("\"'")
    try:
        spec = spec_for_kind(found.get("kind", ""))
    except OpsError as exc:
        raise ParseError(str(exc)) from exc
    capabilities = [c.as_dict() for c in spec.capabilities if c.access == access]
    if not operation:
        if len(capabilities) == 1:
            operation = capabilities[0]["operation"]
        else:
            hits = [c for c in capabilities if any(
                w in c["name"].lower() for w in words if len(w) > 2)]
            if len(hits) == 1:
                operation = hits[0]["operation"]
            elif not hits:
                raise ParseError("Say which operation to use, for example operation=payments.send.")
            else:
                raise ParseError("More than one operation matches: "
                                 + ", ".join(c["operation"] for c in hits) + ".")
    payload = dict(fields)
    if record:
        payload.setdefault("record", record)
    context = {"source_text": raw[:500], "parsed": True, "verb": verb}
    return {"connector_id": found["id"], "target_system": found.get("name", ""),
            "operation": operation, "access": access, "record": record,
            "payload": payload, "context": context,
            "confidence": "high" if explicit else "medium"}


def describe(proposal: dict) -> str:
    """One plain line for a person: what will happen and where."""
    record = f" '{proposal['record']}'" if proposal.get("record") else ""
    return (f"{proposal.get('operation', '')} on {proposal.get('target_system', '')}"
            f"{record} ({proposal.get('access', 'read')})")


class ActionEngine:
    def __init__(self, store: OpsStore, registry: ConnectorRegistry, sign,
                 policies: PolicyEngine | None = None, audit: AuditLog | None = None,
                 outbox: OfflineQueue | None = None, drafts: DraftStore | None = None,
                 transport=None, clock=None, proposal_ttl: timedelta = timedelta(minutes=30)):
        self.store, self.registry, self.sign = store, registry, sign
        self.policies = policies or PolicyEngine(store, clock=clock)
        self.audit = audit or AuditLog(store, clock=clock)
        self.outbox = outbox or OfflineQueue(store, clock=clock)
        self.drafts = drafts or DraftStore(store, clock=clock)
        self.transport, self.clock = transport, clock
        self.proposal_ttl = proposal_ttl

    # ---------------------------------------------------------------- prepare
    def prepare(self, *, connector_id: str, operation: str, payload: dict, requested_by: str,
                record: str = "", context: dict | None = None, source: str = "chat",
                reason: str = "", expectations: dict | None = None) -> dict:
        connector = self.registry.get(connector_id)
        if connector is None:
            raise ProposalError("The connector for this operation was not found.")
        capability = self.registry.find_capability(connector_id, operation)
        assert_no_secrets(payload, "operation payload")
        self.registry.check(connector_id, operation, payload)
        payload = json.loads(canonical(payload))
        proposal = {
            "id": new_id("prop"), "status": "prepared", "target_system": connector["name"],
            "connector_id": connector_id, "connector_kind": connector["kind"],
            "record": (record or "").strip()[:200], "operation": operation,
            "access": capability.access, "payload": payload,
            "payload_hash": digest(payload), "context": redact(context or {}),
            "requested_by": requested_by, "source": source, "reason": str(reason)[:500],
            "expectations": expectations or {}, "authorization": {}, "verification": {},
            "amount": self._amount(payload), "native_request_id": "", "interaction": {},
            "execution_id": "", "error": "", "summary": "",
            "created": iso(now(self.clock)),
            "expires": iso(now(self.clock) + self.proposal_ttl),
        }
        proposal["summary"] = describe(proposal)
        decision = self.policies.evaluate(proposal, requested_by)
        proposal["prepared_reason"] = decision["reason"]
        if not decision["allowed"]:
            proposal["status"] = "rejected"
            proposal["error"] = decision["reason"]
        elif decision["requires_native_authorization"]:
            proposal["status"] = "awaiting_authorization"
        saved = self.store.proposals.put(proposal)
        self.drafts.save({**saved, "draft": True})
        self.audit.append(requested_by, "proposal_prepared", saved["id"],
                          decision["reason"], {"summary": saved["summary"],
                                               "payload_hash": saved["payload_hash"]})
        if saved["status"] == "awaiting_authorization":
            saved = self.request_authorization(saved["id"], requested_by)
        return saved

    def request_authorization(self, proposal_id: str, employee_id: str = "") -> dict:
        """Start the employee's sign-in or approval step inside the native system."""
        proposal = self._require(proposal_id)
        if proposal["status"] != "awaiting_authorization":
            raise ProposalError(
                f"This proposal is {proposal['status']}; it is not waiting for authorization.")
        begin = getattr(self.sign, "begin", None)
        if begin is None:
            raise ProposalError("The OfficeMindSign gateway is not configured for this workspace.")
        started = begin(connector_id=proposal["connector_id"],
                        system=proposal["target_system"], operation=proposal["operation"],
                        payload_hash=proposal["payload_hash"],
                        employee_id=employee_id or proposal.get("requested_by", ""),
                        summary=proposal["summary"])
        proposal.update(native_request_id=started.get("request_id", ""),
                        interaction=started.get("interaction") or {},
                        authorization={})
        saved = self.store.proposals.put(proposal)
        self.audit.append(employee_id or proposal.get("requested_by", "system"),
                          "native_sign_in_started", saved["id"],
                          "The employee must approve in the integrated system.",
                          {"native_system": saved["target_system"],
                           "request_id": saved["native_request_id"]})
        return saved

    # -------------------------------------------------------------- authorize
    def authorize(self, proposal_id: str, reference: str, employee_id: str = "") -> dict:
        """Record the native system's authorization for one exact payload.

        OfficeMind does not approve anything. This step only confirms that the
        integrated system approved, and that its reference matches this operation.
        """
        proposal = self._require(proposal_id)
        if proposal["status"] != "awaiting_authorization":
            raise ProposalError(
                f"This proposal is {proposal['status']}; it is not waiting for authorization.")
        if proposal["expires"] and self._expired(proposal):
            self._set_status(proposal, "expired", "The proposal expired before authorization.")
            raise ProposalError("This proposal has expired. Prepare it again.")
        self._check_payload(proposal)
        try:
            authorization = self.sign.verify(reference, operation=proposal["operation"],
                                             payload_hash=proposal["payload_hash"],
                                             connector_id=proposal["connector_id"],
                                             employee_id=employee_id)
        except SecretInPayload:
            raise
        except Exception as exc:                      # any refusal is a hard stop
            self.audit.append(employee_id or "unknown", "authorization_rejected",
                              proposal["id"], str(exc), {"operation": proposal["operation"]})
            raise SignatureRejected(str(exc)) from exc
        check = self.policies.accepts_authorization(proposal, authorization)
        if not check["ok"]:
            self.audit.append(employee_id or "unknown", "authorization_rejected",
                              proposal["id"], check["reason"],
                              {"reference": authorization.get("reference", "")})
            raise SignatureRejected(check["reason"])
        proposal.update(status="authorized", authorization={
            "reference": authorization.get("reference", ""),
            "native_system": authorization.get("native_system", ""),
            "decision_source": authorization.get("decision_source", "native_system"),
            "decided_by": authorization.get("decided_by", ""),
            "decided_at": authorization.get("decided_at", ""),
            "employee_id": authorization.get("employee_id", ""),
            "at": iso(now(self.clock)),
        })
        saved = self.store.proposals.put(proposal)
        self.audit.append(authorization.get("decided_by", employee_id),
                          "native_authorization_recorded", saved["id"],
                          f"The integrated system authorized {saved['summary']}",
                          {"reference": authorization.get("reference", ""),
                           "payload_hash": saved["payload_hash"]})
        return saved

    # ---------------------------------------------------------------- execute
    def execute(self, proposal_id: str, expectations: dict | None = None) -> dict:
        proposal = self._require(proposal_id)
        if proposal["status"] not in ("authorized", "prepared"):
            raise ProposalError(f"This proposal is {proposal['status']}; it cannot run.")
        if proposal["access"] == "write" and proposal["status"] != "authorized":
            raise ProposalError(
                "A write needs the integrated system's authorization before it runs.")
        if self._expired(proposal):
            self._set_status(proposal, "expired", "The proposal expired before it ran.")
            raise ProposalError("This proposal has expired. Prepare it again.")
        self._check_payload(proposal)
        wanted = expectations if expectations is not None else proposal.get("expectations")
        try:
            result = self.registry.invoke(proposal["connector_id"], proposal["operation"],
                                          proposal["payload"], transport=self.transport)
        except Exception as exc:                      # noqa: BLE001 - reported and queued
            proposal.update(status="failed", error=f"{exc.__class__.__name__}: {exc}"[:500])
            saved = self.store.proposals.put(proposal)
            self.store.record_execution(saved, status="failed", detail=saved["error"])
            self.audit.append(saved.get("requested_by", "system"), "execution_failed", saved["id"],
                              saved["error"], {"operation": saved["operation"]})
            if not isinstance(exc, (CapabilityDenied, SecretInPayload)):
                self.outbox.add(proposal_id=saved["id"], connector_id=saved["connector_id"],
                                operation=saved["operation"], payload=saved["payload"],
                                error=saved["error"])
            raise
        body = getattr(result, "body", None)
        status = getattr(result, "status", None)
        if status is None and isinstance(result, dict):
            status = result.get("status")
            body = result.get("body", result.get("result"))
        proposal.update(status="executed", executed_at=iso(now(self.clock)), error="",
                        result_summary=redact({"status": status, "body": body}))
        saved = self.store.proposals.put(proposal)
        execution = self.store.record_execution(
            saved, status="executed",
            request=redact({"operation": saved["operation"],
                            "system": saved["target_system"],
                            "record": saved.get("record", "")}),
            result=redact({"status": status, "body": body}))
        saved["execution_id"] = execution["id"]
        saved = self.store.proposals.put(saved)
        self.audit.append(saved.get("requested_by", "system"), "executed", saved["id"],
                          f"Ran {saved['summary']}",
                          {"execution": execution["id"], "payload_hash": saved["payload_hash"],
                           "status": status})
        if wanted:
            self.verify(saved["id"], wanted)
            saved = self._require(saved["id"])
        return saved

    # ----------------------------------------------------------------- verify
    def verify(self, proposal_id: str, expectations: dict | None = None) -> dict:
        proposal = self._require(proposal_id)
        if proposal["status"] != "executed":
            raise ProposalError("Only an executed proposal can be verified.")
        execution = self.store.executions.get(proposal.get("execution_id", "")) or {}
        stored = execution.get("result") or proposal.get("result_summary") or {}
        try:
            evidence = ConnectorRegistry.verify_result(
                proposal["operation"], stored, expectations or proposal.get("expectations") or {})
        except VerificationFailed as exc:
            proposal.update(verification={"verified": False, "reason": str(exc)},
                            error=str(exc)[:500], status="failed")
            saved = self.store.proposals.put(proposal)
            self.store.record_execution(saved, status="failed", detail=str(exc), verified=False)
            self.audit.append(saved.get("requested_by", "system"), "verification_failed",
                              saved["id"], str(exc))
            raise
        proposal["verification"] = evidence
        saved = self.store.proposals.put(proposal)
        if execution:
            execution.update(verified=True, verification=evidence)
            self.store.executions.put(execution)
        self.audit.append(saved.get("requested_by", "system"), "verified", saved["id"],
                          "The answer matched the expectation.",
                          {"execution": execution.get("id", ""), "status": evidence.get("status")})
        return saved

    # ------------------------------------------------------------------ misc
    def run_with_authorization(self, *, connector_id: str, operation: str, payload: dict,
                               requested_by: str, reference: str, employee_id: str = "",
                               **kwargs) -> dict:
        """Prepare, record the native authorization and execute, with every stage separate."""
        proposal = self.prepare(connector_id=connector_id, operation=operation,
                                payload=payload, requested_by=requested_by, **kwargs)
        if proposal["status"] == "rejected":
            return proposal
        if proposal["status"] == "awaiting_authorization":
            proposal = self.authorize(proposal["id"], reference, employee_id=employee_id)
        return self.execute(proposal["id"])

    # Names kept for callers written against the earlier lifecycle.
    approve_and_run = run_with_authorization
    authorize_and_run = run_with_authorization

    def retry_offline(self) -> dict:
        """Run queued operations again. Each retry is a fresh governed invocation."""
        def handler(item: dict) -> None:
            proposal = self._require(item["proposal_id"])
            self._check_payload(proposal)
            if proposal["access"] == "write":
                # An unconfirmed write is never repeated on its old authorization: ask
                # the native system again, so a payment cannot run twice.
                proposal.update(status="awaiting_authorization", authorization={},
                                interaction={}, native_request_id="",
                                error="Queued after a failure. The native system must authorize it again.")
                saved = self.store.proposals.put(proposal)
                self.audit.append(saved.get("requested_by", "system"),
                                  "retry_needs_native_authorization", saved["id"],
                                  "A queued write needs a new native authorization.")
                self.request_authorization(saved["id"], saved.get("requested_by", ""))
                return "waiting"
            result = self.registry.invoke(proposal["connector_id"], proposal["operation"],
                                          proposal["payload"], transport=self.transport)
            body = getattr(result, "body", None)
            status = getattr(result, "status", None)
            proposal.update(status="executed", executed_at=iso(now(self.clock)),
                            error="", result_summary=redact({"status": status, "body": body}))
            saved = self.store.proposals.put(proposal)
            self.store.record_execution(saved, status="executed", result=redact(
                {"status": status, "body": body}))
            self.audit.append(saved.get("requested_by", "system"), "executed_after_retry",
                              saved["id"], "Ran a queued operation.", {"status": status})
            return "done"
        return self.outbox.retry(handler)

    def pending(self) -> list[dict]:
        return [p for p in self.store.proposals.list()
                if p.get("status") in ("awaiting_authorization", "authorized")]

    def proposals(self, limit: int = 50) -> list[dict]:
        rows = sorted(self.store.proposals.list(), key=lambda p: p.get("created", ""), reverse=True)
        return rows[:limit]

    def expire_stale(self) -> int:
        changed = 0
        for proposal in self.store.proposals.list():
            if proposal.get("status") in ("prepared", "awaiting_authorization", "authorized") \
                    and self._expired(proposal):
                self._set_status(proposal, "expired", "The proposal expired.")
                changed += 1
        return changed

    def _expired(self, proposal: dict) -> bool:
        try:
            from .base import parse_iso
            return parse_iso(proposal["expires"]) <= now(self.clock)
        except (KeyError, ValueError):
            return True

    @staticmethod
    def _amount(payload: dict):
        value = payload.get("amount") if isinstance(payload, dict) else None
        try:
            return float(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None

    def _require(self, proposal_id: str) -> dict:
        proposal = self.store.proposals.get(proposal_id)
        if proposal is None:
            raise ProposalError("That proposal was not found.")
        return proposal

    def _check_payload(self, proposal: dict) -> None:
        assert_no_secrets(proposal.get("payload") or {}, "operation payload")
        if digest(proposal.get("payload") or {}) != proposal.get("payload_hash"):
            self._set_status(proposal, "rejected",
                             "The payload changed after authorization. Prepare it again.")
            self.audit.append(proposal.get("requested_by", "system"), "payload_changed",
                              proposal["id"], "The stored payload no longer matches its hash.")
            raise ProposalError("The payload changed after authorization. Prepare the operation again.")

    def _set_status(self, proposal: dict, status: str, reason: str = "") -> dict:
        proposal["status"] = status
        if reason:
            proposal["error"] = reason
        saved = self.store.proposals.put(proposal)
        self.audit.append(saved.get("requested_by", "system"), f"proposal_{status}", saved["id"], reason)
        return saved
