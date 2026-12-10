"""Approval requests: a "Wait for approval" node creates one; the owners decide.

Each approver is an *agent*; the agent forwards the request to the employee it works for
(its owner). Stored one file per request in ``approvals/``. Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..data import sample
from .datastore import RecordStore, new_id, now_iso
from .node_config import APPROVAL_MODES, manager_of, owner_of

PENDING, APPROVED, REJECTED, EXPIRED = "pending", "approved", "rejected", "expired"


class ApprovalStore:
    def __init__(self, workspace):
        self.store = RecordStore(workspace, "approvals")

    def create(self, *, flow_id: str, flow_name: str, run_id: str, node_id: str, config: dict,
               title: str = "", context: dict | None = None, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        steps = []
        for agent_id in config.get("approvers", []):
            owner = owner_of(agent_id)
            steps.append({"agent_id": agent_id, "agent": sample.agent(agent_id).get("name", ""),
                          "employee_id": owner.get("id", ""), "employee": owner.get("name", ""),
                          "status": PENDING, "comment": "", "decided": ""})
        mode = config.get("mode", APPROVAL_MODES[0])
        record = {
            "id": new_id("ap"), "flow_id": flow_id, "flow": flow_name, "run_id": run_id,
            "node_id": node_id, "title": title or f"Approval for {flow_name}",
            "message": config.get("message", ""), "mode": mode, "notify_via": config.get("notify_via", "In app"),
            "steps": steps, "status": PENDING if steps else APPROVED,
            "due": (now + timedelta(hours=float(config.get("timeout_hours", 24)))).isoformat(timespec="seconds"),
            "on_timeout": config.get("on_timeout", "Reject"), "context": context or {},
            "escalated_to": "", "created": now.isoformat(timespec="seconds"),
        }
        return self.store.put(record)

    def pending(self) -> list[dict]:
        return [r for r in self.store.list() if r["status"] == PENDING]

    def for_employee(self, employee_id: str) -> list[dict]:
        """Requests waiting for this person (respects 'in order' mode)."""
        out = []
        for r in self.pending():
            for i, s in enumerate(r["steps"]):
                if s["employee_id"] != employee_id and r.get("escalated_to") != employee_id:
                    continue
                if s["status"] == PENDING and (r["mode"] != APPROVAL_MODES[2]
                                               or all(p["status"] == APPROVED for p in r["steps"][:i])):
                    out.append(r)
                    break
        return out

    def decide(self, approval_id: str, employee_id: str, approve: bool, comment: str = "") -> dict:
        record = self.store.get(approval_id)
        if record is None:
            raise KeyError(approval_id)
        if record["status"] != PENDING:
            raise ValueError("This request has already been decided.")
        step = next((s for s in record["steps"] if s["employee_id"] == employee_id and s["status"] == PENDING),
                    None)
        if step is None and record.get("escalated_to") == employee_id:
            for s in record["steps"]:
                if s["status"] == PENDING:
                    s["status"], s["comment"], s["decided"] = (APPROVED if approve else REJECTED), comment, now_iso()
            record["status"] = APPROVED if approve else REJECTED
            return self.store.put(record)
        if step is None:
            raise ValueError("This person is not an approver for the request.")
        step.update(status=APPROVED if approve else REJECTED, comment=comment, decided=now_iso())
        record["status"] = self._outcome(record)
        return self.store.put(record)

    @staticmethod
    def _outcome(record: dict) -> str:
        statuses = [s["status"] for s in record["steps"]]
        if record["mode"] == APPROVAL_MODES[0]:                       # any one approver
            if APPROVED in statuses:
                return APPROVED
            return REJECTED if all(s == REJECTED for s in statuses) else PENDING
        if REJECTED in statuses:                                      # all / in order
            return REJECTED
        return APPROVED if all(s == APPROVED for s in statuses) else PENDING

    def expire_due(self, now: datetime | None = None) -> list[dict]:
        """Apply each overdue request's 'if nobody answers' choice."""
        now = now or datetime.now(timezone.utc)
        changed = []
        for r in self.pending():
            if datetime.fromisoformat(r["due"]) > now:
                continue
            rule = r.get("on_timeout", "Reject")
            if rule == "Approve":
                r["status"] = APPROVED
            elif rule == "Escalate to manager" and not r.get("escalated_to"):
                boss = next((manager_of(s["agent_id"]) for s in r["steps"] if manager_of(s["agent_id"])), {})
                if boss:
                    r["escalated_to"] = boss["id"]
                    r["due"] = (now + timedelta(hours=24)).isoformat(timespec="seconds")
                else:
                    r["status"] = EXPIRED
            else:
                r["status"] = REJECTED if rule == "Reject" else EXPIRED
            changed.append(self.store.put(r))
        return changed
