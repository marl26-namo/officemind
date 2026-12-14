"""Team access, workflow activation and execution limits.

Three simple rules, kept in the workspace so they travel with a backup:

* **Team** – people with a role: owner, editor, runner or viewer.
* **Sharing** – a workflow is shared with one person at one role.
* **Limits** – a workflow may start at most *n* runs per day (0 means no limit).

Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import date, datetime

from ...services.datastore import RecordStore, new_id, now_iso

ROLES = ("owner", "editor", "runner", "viewer")
# What each role may do.
_RIGHTS = {
    "owner": {"view", "edit", "run", "share", "delete"},
    "editor": {"view", "edit", "run"},
    "runner": {"view", "run"},
    "viewer": {"view"},
}


class AccessError(ValueError):
    """The person or the role is not valid."""


class AccessStore:
    def __init__(self, workspace):
        self.people = RecordStore(workspace, "team")
        self.shares = RecordStore(workspace, "shares")

    # -- people ----------------------------------------------------------
    def add_member(self, name: str, email: str, role: str = "viewer") -> dict:
        name = str(name or "").strip()
        if not name:
            raise AccessError("Enter the person's name.")
        if role not in ROLES:
            raise AccessError(f"Unknown role {role!r}.")
        record = self.people.put({"id": new_id("tm"), "name": name,
                                  "email": str(email or "").strip().lower(),
                                  "role": role, "created": now_iso()})
        return record

    def members(self) -> list[dict]:
        return sorted(self.people.list(), key=lambda r: str(r.get("name", "")).lower())

    def member(self, member_id: str) -> dict | None:
        return self.people.get(member_id)

    def remove_member(self, member_id: str) -> None:
        self.people.delete(member_id)
        for share in self.shares.list():
            if share.get("member_id") == member_id:
                self.shares.delete(share["id"])

    # -- sharing ---------------------------------------------------------
    def share(self, flow_id: str, member_id: str, role: str = "runner") -> dict:
        if role not in ROLES:
            raise AccessError(f"Unknown role {role!r}.")
        if self.member(member_id) is None:
            raise AccessError("Choose a person from the team list.")
        existing = next((s for s in self.shares.list()
                         if s.get("flow_id") == flow_id
                         and s.get("member_id") == member_id), None)
        if existing:
            return self.shares.update(existing["id"], role=role)
        return self.shares.put({"id": new_id("sh"), "flow_id": str(flow_id),
                                "member_id": member_id, "role": role,
                                "created": now_iso()})

    def unshare(self, flow_id: str, member_id: str) -> None:
        for share in self.shares.list():
            if share.get("flow_id") == flow_id and share.get("member_id") == member_id:
                self.shares.delete(share["id"])

    def shared_with(self, flow_id: str) -> list[dict]:
        people = {p["id"]: p for p in self.people.list()}
        out = []
        for share in self.shares.list():
            if share.get("flow_id") != flow_id:
                continue
            person = people.get(share.get("member_id"))
            if person is not None:
                out.append({**share, "name": person.get("name"),
                            "email": person.get("email")})
        return sorted(out, key=lambda s: str(s.get("name", "")).lower())

    def role_for(self, flow_id: str, member_id: str) -> str:
        for share in self.shares.list():
            if share.get("flow_id") == flow_id and share.get("member_id") == member_id:
                return str(share.get("role") or "viewer")
        person = self.member(member_id) or {}
        return str(person.get("role") or "")

    def can(self, flow_id: str, member_id: str, action: str) -> bool:
        role = self.role_for(flow_id, member_id)
        return action in _RIGHTS.get(role, set())


class ExecutionLimits:
    """A daily cap per workflow, checked before a run is queued."""

    def __init__(self, workspace):
        self.store = RecordStore(workspace, "limits")

    def set_limit(self, flow_id: str, per_day: int) -> dict:
        record = self._record(flow_id)
        per_day = max(0, int(per_day or 0))
        if record:
            return self.store.update(record["id"], per_day=per_day)
        return self.store.put({"id": new_id("lim"), "flow_id": str(flow_id),
                               "per_day": per_day, "created": now_iso()})

    def limit(self, flow_id: str) -> int:
        record = self._record(flow_id)
        return int((record or {}).get("per_day") or 0)

    def _record(self, flow_id: str) -> dict | None:
        return next((r for r in self.store.list()
                     if r.get("flow_id") == str(flow_id)), None)

    def runs_today(self, history, flow_id: str, today: date | None = None) -> int:
        day = (today or date.today()).isoformat()
        return sum(1 for run in history.list_runs(flow_id=flow_id, limit=1000)
                   if str(run.get("started") or "").startswith(day))

    def allowed(self, history, flow_id: str) -> tuple[bool, str]:
        """``(True, note)`` when a run may start now."""
        per_day = self.limit(flow_id)
        if not per_day:
            return True, ""
        used = self.runs_today(history, flow_id)
        if used >= per_day:
            return False, (f"This workflow reached its limit of {per_day} run(s) today. "
                           "It can run again tomorrow.")
        left = per_day - used
        return True, f"{left} run(s) left today."


def is_active(flow: dict) -> bool:
    return str(flow.get("status") or "") in ("active", "running")


def set_active(flow: dict, active: bool) -> dict:
    """Activate or deactivate a workflow. A running one keeps its state on save."""
    flow["status"] = "active" if active else "paused"
    flow["activated"] = active
    flow["modified"] = datetime.now().isoformat(timespec="seconds")
    return flow
