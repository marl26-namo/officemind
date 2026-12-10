"""Governance: what OfficeMind may attempt, audit evidence and offline recovery.

OfficeMind does not decide who may approve what. The integrated system owns its
identity, roles and approval rules. :class:`PolicyEngine` only sets the boundary of
what OfficeMind may prepare and execute, and records that a write reached the native
system's own authorization step.

* :class:`AuditLog` appends one evidence row per action and keeps a hash chain, so a
  deleted or edited row is detectable.
* :class:`OfflineQueue` holds operations that could not run because a system was
  unreachable. They are retried later; nothing is executed twice.

Plain Python, no Qt.
"""
from __future__ import annotations

from .base import OpsError, canonical, digest, iso, now, redact
from .store import OpsStore, new_id

POLICY_ID = "policy_default"

DEFAULT_POLICY = {
    "id": POLICY_ID, "name": "Default operations policy",
    "allow_reads": True, "reads_require_native_authorization": False,
    "writes_require_native_authorization": True,
    "allow_operations": [], "deny_operations": [], "require_reason": False,
    "notes": "",
}


class PolicyDenied(OpsError):
    pass


class PolicyEngine:
    """The local boundary. Approval decisions stay inside the integrated system."""

    def __init__(self, store: OpsStore, clock=None):
        self.store, self.clock = store, clock

    def get(self) -> dict:
        return self.store.policies.get(POLICY_ID) or dict(DEFAULT_POLICY)

    def save(self, changes: dict) -> dict:
        record = {**self.get(), **{k: v for k, v in changes.items() if k in DEFAULT_POLICY}}
        record["id"] = POLICY_ID
        if not isinstance(record.get("allow_operations"), list):
            raise PolicyDenied("Allowed operations must be a list.")
        if not isinstance(record.get("deny_operations"), list):
            raise PolicyDenied("Blocked operations must be a list.")
        if not record.get("writes_require_native_authorization", True):
            raise PolicyDenied(
                "A write always needs the native system's authorization; the policy is invalid.")
        return self.store.policies.put(record)

    def evaluate(self, proposal: dict, actor: str) -> dict:
        """Return the local decision for one prepared operation, before anything runs."""
        policy = self.get()
        operation = proposal.get("operation", "")
        access = proposal.get("access", "read")
        if not actor:
            return self._deny("An operation needs an employee.")
        if policy.get("require_reason") and not str(proposal.get("reason") or "").strip():
            return self._deny("This policy needs a reason for each operation.")
        if operation in (policy.get("deny_operations") or []):
            return self._deny(f"{operation} is blocked by policy.")
        allowed_ops = policy.get("allow_operations") or []
        if allowed_ops and operation not in allowed_ops:
            return self._deny(f"{operation} is not in the allowed operations list.")
        if access == "read":
            if not policy.get("allow_reads", True):
                return self._deny("Reads are switched off by policy.")
            return {"allowed": True, "reason": "Read operation allowed.",
                    "requires_native_authorization":
                        bool(policy.get("reads_require_native_authorization"))}
        return {"allowed": True,
                "reason": "Write prepared. The integrated system decides its authorization.",
                "requires_native_authorization": True}

    @staticmethod
    def _deny(reason: str) -> dict:
        return {"allowed": False, "reason": reason, "requires_native_authorization": True}

    def accepts_authorization(self, proposal: dict, authorization: dict) -> dict:
        """Accept only a reference the native system issued for this system and payload."""
        if not authorization.get("reference"):
            return {"ok": False, "reason": "No native authorization reference was given."}
        if authorization.get("decision_source") != "native_system":
            return {"ok": False,
                    "reason": "The decision did not come from the integrated system."}
        native = authorization.get("native_system")
        if native and proposal.get("target_system") and \
                native.casefold() != str(proposal["target_system"]).casefold():
            return {"ok": False,
                    "reason": "This authorization belongs to a different system."}
        return {"ok": True, "reason": "Native authorization recorded."}


class AuditLog:
    """Append-only evidence with a hash chain."""

    def __init__(self, store: OpsStore, clock=None):
        self.store, self.clock = store, clock

    def append(self, actor: str, action: str, subject: str, detail: str = "",
               evidence=None) -> dict:
        rows = self._ordered()
        previous = rows[-1]["hash"] if rows else ""
        record = {"id": new_id("aud"), "seq": len(rows) + 1, "actor": actor or "system",
                  "action": action, "subject": subject, "detail": str(detail)[:1000],
                  "evidence": redact(evidence or {}), "at": iso(now(self.clock)), "prev": previous}
        record["hash"] = digest({k: record[k] for k in (
            "seq", "actor", "action", "subject", "detail", "evidence", "at", "prev")})
        return self.store.audit.put(record)

    def list(self, limit: int = 100) -> list[dict]:
        return list(reversed(self._ordered()))[:limit]

    def verify(self) -> bool:
        previous = ""
        for row in self._ordered():
            expected = digest({k: row[k] for k in (
                "seq", "actor", "action", "subject", "detail", "evidence", "at", "prev")})
            if row.get("prev") != previous or row.get("hash") != expected:
                return False
            previous = row["hash"]
        return True

    def _ordered(self) -> list[dict]:
        return sorted(self.store.audit.list(), key=lambda r: r.get("seq", 0))


class OfflineQueue:
    """Operations waiting for a system that could not be reached."""

    def __init__(self, store: OpsStore, clock=None):
        self.store, self.clock = store, clock

    def add(self, *, proposal_id: str, connector_id: str, operation: str, payload: dict,
            error: str = "") -> dict:
        item = self.store.outbox.put({
            "id": new_id("out"), "proposal_id": proposal_id, "connector": connector_id,
            "operation": operation, "payload": canonical(payload), "status": "pending",
            "attempts": 0, "error": error[:500], "queued": iso(now(self.clock)),
        })
        return item

    def pending(self) -> list[dict]:
        return [r for r in self.store.outbox.list() if r.get("status") == "pending"]

    def waiting(self) -> list[dict]:
        """Items a retry moved back to the native authorization step."""
        return [r for r in self.store.outbox.list()
                if r.get("status") == "awaiting_authorization"]

    def mark(self, item_id: str, status: str, detail: str = "") -> dict:
        item = self.store.outbox.get(item_id) or {}
        item.update(status=status, error=detail[:500], attempts=int(item.get("attempts", 0)) + 1,
                    updated=iso(now(self.clock)))
        return self.store.outbox.put(item)

    def retry(self, handler) -> dict:
        """Call ``handler(item)`` for each waiting operation; keep the failed ones.

        A handler returns ``"waiting"`` when the operation must not run yet (for
        example a write that needs a new native authorization). The item then stops
        being an offline retry but stays visible as awaiting authorization.
        """
        done, failed, waiting = [], [], []
        for item in self.pending():
            try:
                outcome = handler(item)
            except Exception as exc:                      # noqa: BLE001 - kept for a later retry
                self.mark(item["id"], "pending", f"{exc.__class__.__name__}: {exc}")
                failed.append(item["id"])
            else:
                if outcome == "waiting":
                    self.mark(item["id"], "awaiting_authorization")
                    waiting.append(item["id"])
                else:
                    self.mark(item["id"], "done")
                    done.append(item["id"])
        return {"done": done, "failed": failed, "waiting": waiting}
