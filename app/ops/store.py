"""Operational records: connectors, policies, workflow state, proposals, results, audit.

These folders never hold a copy of an employee, supplier, invoice, payment or any other
business record. They hold what an operations layer needs to act safely:

``ops/connectors``   approved connector settings (secrets live in the vault, not here)
``ops/policies``     approval and permission policies
``ops/proposals``    prepared operations, their payload hash and status
``ops/executions``   what actually ran, its result and verification evidence
``ops/audit``        append-only audit evidence with a hash chain
``ops/sync``         rate counters and last-sync metadata per connector
``ops/drafts``       short-lived working copies, purged when they expire
``ops/outbox``       operations waiting for a system that was unreachable

There is deliberately no folder of employee accounts, roles or approval decisions:
the integrated system owns those records. OfficeMind keeps only the reference that
system returned for one operation.

Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..services.datastore import RecordStore, new_id, now_iso
from .base import assert_no_secrets, iso, now

FOLDERS = {
    "connectors": "ops/connectors",
    "policies": "ops/policies",
    "proposals": "ops/proposals",
    "executions": "ops/executions",
    "audit": "ops/audit",
    "sync": "ops/sync",
    "drafts": "ops/drafts",
    "outbox": "ops/outbox",
}

# Names that must never be used as an operations folder: they are business records
# and stay in their own systems of record.
RESERVED_BUSINESS_FOLDERS = (
    "employees", "staff", "suppliers", "vendors", "finance", "ledger", "payroll",
    "invoices", "documents", "customers", "assets", "inventory",
)


class OpsStore:
    """All operational folders for one workspace. Memory only when there is none."""

    def __init__(self, workspace):
        self.workspace = workspace
        self._stores: dict[str, RecordStore] = {}

    def folder(self, name: str) -> RecordStore:
        if name in RESERVED_BUSINESS_FOLDERS:
            raise ValueError(f"'{name}' is a business record folder; OfficeMind does not keep it.")
        if name not in FOLDERS:
            raise ValueError(f"Unknown operations folder '{name}'.")
        if name not in self._stores:
            self._stores[name] = RecordStore(self.workspace, FOLDERS[name])
        return self._stores[name]

    @property
    def connectors(self):
        return self.folder("connectors")

    @property
    def policies(self):
        return self.folder("policies")

    @property
    def proposals(self):
        return self.folder("proposals")

    @property
    def executions(self):
        return self.folder("executions")

    @property
    def audit(self):
        return self.folder("audit")

    @property
    def sync(self):
        return self.folder("sync")

    @property
    def drafts(self):
        return self.folder("drafts")

    @property
    def outbox(self):
        return self.folder("outbox")

    def record_execution(self, proposal: dict, *, status: str, request=None, result=None,
                         verified: bool | None = None, detail: str = "") -> dict:
        """Keep one result row for one proposal. No business records are copied."""
        record = {
            "id": new_id("exe"), "proposal_id": proposal["id"],
            "connector": proposal["connector_id"], "operation": proposal["operation"],
            "record": proposal.get("record", ""), "status": status,
            "request": request or {}, "result": result, "verified": verified,
            "detail": detail[:1000], "finished": now_iso(),
        }
        return self.executions.put(record)


class DraftStore:
    """Short-lived drafts and caches, with a fixed lifetime and no credentials."""

    def __init__(self, store: OpsStore, ttl: timedelta = timedelta(hours=1), clock=None):
        self.store, self.ttl, self.clock = store, ttl, clock

    def save(self, draft: dict) -> dict:
        assert_no_secrets(draft, "draft")
        item = dict(draft)
        item.setdefault("id", new_id("draft"))
        item["created"] = iso(now(self.clock))
        item["expires"] = iso(now(self.clock) + self.ttl)
        return self.store.drafts.put(item)

    def get(self, draft_id: str) -> dict | None:
        item = self.store.drafts.get(draft_id)
        if item is None:
            return None
        if self._expired(item):
            self.store.drafts.delete(draft_id)
            return None
        return item

    def purge(self) -> int:
        removed = 0
        for item in self.store.drafts.list():
            if self._expired(item):
                self.store.drafts.delete(item["id"])
                removed += 1
        return removed

    def _expired(self, item: dict) -> bool:
        try:
            return datetime.fromisoformat(item["expires"]) <= now(self.clock)
        except (KeyError, ValueError):
            return True
