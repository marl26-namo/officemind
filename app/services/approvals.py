"""Approval requests: a "Wait for approval" node creates one; the owners decide.

Each approver is an *agent*; the agent forwards the request to the employee it works for
(its owner). Stored one file per request in ``approvals/``. Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..data import sample
from .approval_table import (
    ApprovalTableConfig, ApprovalTableError, decision_of_row, ensure_table,
    fetch_rows, push as push_row,
)
from .datastore import RecordStore, new_id, now_iso
from .node_config import APPROVAL_MODES, manager_of, owner_of

PENDING, APPROVED, REJECTED, EXPIRED = "pending", "approved", "rejected", "expired"


def decision_email(record: dict) -> tuple[str, str, str]:
    """``(subject, body, code)`` for the mail that reports a decision."""
    code = str(record.get("id") or "")
    status = str(record.get("status") or "").upper()
    title = str(record.get("title") or record.get("flow") or "a workflow request")
    subject = f"Approval {code} {status or 'updated'}: {title}"
    lines = [
        f"The request is {status or 'updated'}.",
        "",
        f"Approval: {code}",
        f"Title: {title}",
        f"Workflow: {record.get('flow') or record.get('flow_id') or 'not named'}",
        f"Decided by: {record.get('decided_by') or 'a person'}",
        f"Decided at: {record.get('decided_at') or now_iso()}",
    ]
    if record.get("comment"):
        lines.append(f"Comment: {record['comment']}")
    lines += ["", "The workflow goes on from here."]
    return subject, "\n".join(lines), code


def send_decision_email(mail, record: dict, send=None) -> str:
    """Email the decision back to the mailbox the agents send from.

    Returns a short note for the step or the page. ``mail`` is a
    :class:`app.agents.channels.ChannelConfig`; ``send`` lets a test answer instead.
    """
    from ..agents import channels

    if mail is None or not getattr(mail, "can_send_email", False):
        return "No mailbox is ready, so the decision email was not sent."
    to = (channels.email_address(getattr(mail, "mail_from", ""))
          or channels.email_address(getattr(mail, "smtp_user", ""))
          or channels.email_address(getattr(mail, "imap_user", "")))
    if not to:
        return "No agent mailbox address is set, so the decision email was not sent."
    subject, body, _code = decision_email(record)
    sender = send or (lambda cfg, address, title, text: channels.send_email_smtp(
        cfg, address, title, text, []))
    try:
        sender(mail, to, subject, body)
    except Exception as exc:                # noqa: BLE001 - shown as a note
        return f"The decision email did not go out: {exc}"
    return f"Decision emailed to {to}."


def _aware(moment: datetime) -> datetime:
    """A moment with a time zone, so it can be compared with a stored ISO time."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def _pair(due: datetime, now: datetime) -> tuple[datetime, datetime]:
    """Two moments of the same kind (both aware or both naive), ready to compare."""
    if (due.tzinfo is None) == (now.tzinfo is None):
        return due, now
    return _aware(due), _aware(now)


class ApprovalStore:
    """Approval requests, plus the shared approvals table when one is set up.

    The table is the place in the middle: every request and every decision is
    written there, so a decision made in the database also moves the workflow on.
    """

    def __init__(self, workspace, table=None):
        self.workspace = workspace
        self.store = RecordStore(workspace, "approvals")
        self.table = (table if table is not None
                      else ApprovalTableConfig.from_workspace(workspace))
        self.table_error = ""
        self._table_ready = False

    # -- the shared table -------------------------------------------------
    def ensure_table(self) -> bool:
        """Make the shared table when it is missing. Returns True when it is ready."""
        if self.table is None or not self.table.enabled:
            return False
        try:
            ensure_table(self.table)
            self._table_ready = True
            self.table_error = ""
            return True
        except ApprovalTableError as exc:
            self.table_error = str(exc)
            self._table_ready = False
            return False

    def save(self, record: dict) -> dict:
        """Save one request and write it to the shared table."""
        saved = self.store.put(record)
        self._sync_table(saved)
        if saved.get("online") and saved.get("status") != PENDING:
            from . import approval_online
            approval_online.close(self.workspace, saved)
        return saved

    def table_note(self) -> str:
        """A short line for the log: where the request or the decision was written."""
        if self.table is None or not self.table.enabled:
            return ""
        if self.table_error:
            return f"The approvals table was not written: {self.table_error}"
        return f"Written to the approvals table ({self.table.describe()})."

    def _sync_table(self, record: dict) -> None:
        """Best effort: a table problem never stops an approval."""
        if self.table is None or not self.table.enabled:
            return
        try:
            if not self._table_ready:
                ensure_table(self.table)
                self._table_ready = True
            push_row(self.table, record)
            self.table_error = ""
        except ApprovalTableError as exc:
            self.table_error = str(exc)

    def pull_decisions(self) -> list[dict]:
        """Apply decisions made in the shared table (a person clicked Approve there)."""
        if self.table is None or not self.table.enabled or not self.ensure_table():
            return []
        changed = []
        for row in fetch_rows(self.table):
            decision = decision_of_row(row)
            if decision["status"] not in (APPROVED, REJECTED):
                continue
            current = self.store.get(decision["id"])
            if not isinstance(current, dict) or current.get("status") != PENDING:
                continue
            applied = self._apply_remote(current, decision["status"] == APPROVED,
                                         decision["decided_by"], decision["comment"])
            changed.append(self.save(applied))
        return changed

    def _apply_remote(self, record: dict, approve: bool, decided_by: str,
                      comment: str) -> dict:
        """Mark every waiting step with the answer that came from the table."""
        for step in record.get("steps") or []:
            if step.get("status") == PENDING:
                step["status"] = APPROVED if approve else REJECTED
                step["decided"] = now_iso()
                step["comment"] = comment or step.get("comment", "")
        record["status"] = APPROVED if approve else REJECTED
        record["decided_by"] = decided_by or "the approvals table"
        record["decided_at"] = now_iso()
        record["comment"] = comment
        return record

    def create(self, *, flow_id: str, flow_name: str, run_id: str, node_id: str, config: dict,
               title: str = "", context: dict | None = None, now: datetime | None = None,
               owner_lookup=None) -> dict:
        """Make a request. ``owner_lookup`` finds the real employee of an agent."""
        now = _aware(now or datetime.now(timezone.utc))
        steps = []
        for agent_id in config.get("approvers", []):
            owner = (owner_lookup(agent_id) if owner_lookup is not None else None) or owner_of(agent_id)
            steps.append({"agent_id": agent_id, "agent": sample.agent(agent_id).get("name", ""),
                          "employee_id": owner.get("id", ""), "employee": owner.get("name", ""),
                          "email": str(owner.get("email") or "").strip().lower(),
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
            "decided_by": "", "decided_at": "", "comment": "",
        }
        return self.save(record)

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

    def decide(self, approval_id: str, employee_id: str, approve: bool, comment: str = "",
               employee_name: str = "", employee_email: str = "",
               any_pending: bool = False) -> dict:
        record = self.store.get(approval_id)
        if record is None:
            raise KeyError(approval_id)
        if record["status"] != PENDING:
            raise ValueError("This request has already been decided.")
        step = next((s for s in record["steps"] if s["employee_id"] == employee_id and s["status"] == PENDING),
                    None)
        if step is None and any_pending:
            # Decided in the app by the owner: the first waiting step answers.
            step = next((s for s in record["steps"] if s["status"] == PENDING), None)
        if step is None and employee_name:
            # A request made before the staff list was linked keeps an older employee id.
            step = next((s for s in record["steps"] if s["status"] == PENDING
                         and s.get("employee") == employee_name), None)
        if step is None and employee_email:
            # The answer came from the mailbox of the approver, so the address decides.
            address = employee_email.strip().lower()
            step = next((s for s in record["steps"] if s["status"] == PENDING
                         and str(s.get("email") or "").strip().lower() == address), None)
        if step is None and employee_id and record.get("escalated_to") == employee_id:
            for s in record["steps"]:
                if s["status"] == PENDING:
                    s["status"], s["comment"], s["decided"] = (APPROVED if approve else REJECTED), comment, now_iso()
            record["status"] = APPROVED if approve else REJECTED
            record.update(                          decided_by=employee_email or employee_name or employee_id,
                          decided_at=now_iso(), comment=comment)
            return self.save(record)
        if step is None:
            raise ValueError("This person is not an approver for the request.")
        step.update(status=APPROVED if approve else REJECTED, comment=comment, decided=now_iso())
        record["status"] = self._outcome(record)
        record.update(decided_by=(employee_email or employee_name
                                  or step.get("email") or step.get("employee") or employee_id),
                      decided_at=now_iso(), comment=comment)
        return self.save(record)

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
            try:
                due = datetime.fromisoformat(r["due"])
            except (TypeError, ValueError):
                continue                  # a damaged time must not stop the clock
            due, moment = _pair(due, now)
            if due > moment:
                continue
            rule = r.get("on_timeout", "Reject")
            if rule == "Approve":
                r["status"] = APPROVED
            elif rule == "Escalate to manager" and not r.get("escalated_to"):
                boss = next((manager_of(s["agent_id"]) for s in r["steps"] if manager_of(s["agent_id"])), {})
                if boss:
                    r["escalated_to"] = boss["id"]
                    r["due"] = (_aware(now) + timedelta(hours=24)).isoformat(timespec="seconds")
                else:
                    r["status"] = EXPIRED
            else:
                r["status"] = REJECTED if rule == "Reject" else EXPIRED
            r["decided_at"] = r.get("decided_at") or now_iso()
            r["decided_by"] = r.get("decided_by") or "the clock (time ran out)"
            changed.append(self.save(r))
        return changed
