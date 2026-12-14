"""Keep approvals in two databases: the online web API and the local log.

The admin defines the approvals table and pushes it to the Next.js project in
``web/`` (on Vercel). The app then only checks that online table, writes each
waiting approval's row into it, and reads the rows and the answers back into a
local SQLite log, so the project has its own copy that works with no network.

Both sides keep the same row shape (``approval_table.COLUMNS``), so a row from the
online table goes into the local log without a change.

No Qt here.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import approval_online, approval_schema
from .approval_table import row_of

TABLE_NAME = approval_schema.DEFAULT_TABLE
LOG_FILE = "settings/approvals_offline.sqlite"

SCHEMA = """CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '', approvers TEXT NOT NULL DEFAULT '',
    decided_by TEXT NOT NULL DEFAULT '', decided_at TEXT NOT NULL DEFAULT '',
    comment TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '', online_row INTEGER NOT NULL DEFAULT 0,
    raw TEXT NOT NULL DEFAULT '{}')"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ApprovalLog:
    """The local copy of the online approvals, in one SQLite file."""

    def __init__(self, workspace=None, path: str | Path | None = None):
        self.workspace = workspace
        if path is None:
            folder = workspace.folder("settings") if workspace is not None else Path("settings")
            path = Path(folder) / "approvals_offline.sqlite"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute(SCHEMA)
            db.commit()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def upsert(self, row: dict, source: str = "online", online_row: int = 0) -> None:
        """Write one approval row, from the online table or from the workflow."""
        raw = dict(row or {})
        record_id = str(raw.get("id") or "").strip()
        if not record_id:
            return
        updated = str(raw.get("updated") or raw.get("created") or _now())
        with closing(self._connect()) as db:
            db.execute(
                "INSERT INTO approvals (id, title, status, approvers, decided_by, decided_at, "
                "comment, updated, source, online_row, raw) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title, status=excluded.status, "
                "approvers=excluded.approvers, decided_by=excluded.decided_by, "
                "decided_at=excluded.decided_at, comment=excluded.comment, "
                "updated=excluded.updated, source=excluded.source, "
                "online_row=excluded.online_row, raw=excluded.raw",
                (record_id, str(raw.get("title") or ""), str(raw.get("status") or ""),
                 _text(raw.get("approvers")), str(raw.get("decided_by") or ""),
                 str(raw.get("decided_at") or ""), str(raw.get("comment") or ""),
                 updated, source, int(online_row or 0), json.dumps(raw)))
            db.commit()

    def rows(self, limit: int = 200) -> list[dict]:
        """The logged approvals, newest first."""
        with closing(self._connect()) as db:
            found = db.execute(
                "SELECT * FROM approvals ORDER BY updated DESC, id LIMIT ?",
                (max(1, int(limit)),)).fetchall()
        return [{**dict(row), "raw": json.loads(row["raw"] or "{}")} for row in found]

    def get(self, record_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM approvals WHERE id = ?",
                             (str(record_id),)).fetchone()
        return {**dict(row), "raw": json.loads(row["raw"] or "{}")} if row else None

    def count(self) -> int:
        with closing(self._connect()) as db:
            return int(db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0])

    def close(self) -> None:
        """Nothing stays open; kept so a caller can close the log like a store."""


def _text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value) if value is not None else ""


# ------------------------------------------------------------------ the bridge
def push_record(workspace, base: str, record: dict, schema: dict | None = None) -> dict:
    """Webhook: send one approval row to the online table the admin made."""
    row = row_of(record) if "approvers" not in record else dict(record)
    return approval_schema.push_row(workspace, base, row, schema)


def push_pending(workspace, base: str, schema: dict | None = None) -> int:
    """Send every waiting approval of the workspace to the online table."""
    from .approvals import ApprovalStore

    sent = 0
    for record in ApprovalStore(workspace).pending():
        try:
            push_record(workspace, base, record, schema)
            sent += 1
        except Exception:              # the local copy still works without the network
            continue
    return sent


def pull_rows(workspace, base: str, since: int = 0, schema: dict | None = None) -> list[dict]:
    """Read the online rows, with their row ids."""
    return approval_schema.rows(workspace, base, since=since, schema=schema)


def sync(workspace, base: str, log: ApprovalLog | None = None) -> dict:
    """Check the online table, send what waits, read the rows back into the log."""
    log = log or ApprovalLog(workspace)
    schema = approval_schema.load(workspace)
    report = {"pushed": 0, "pulled": 0, "votes": 0, "logged": log.count(),
              "table": schema["name"], "checked": False, "warnings": []}
    try:
        answer = approval_schema.check(workspace, base, schema)
        report["checked"] = bool(answer.get("exists"))
        report["missing"] = list(answer.get("missing") or [])
    except Exception as exc:          # noqa: BLE001 - shown on the page
        report["error"] = str(exc)
    if not report["checked"]:
        return report
    try:
        report["pushed"] = push_pending(workspace, base, schema)
    except Exception as exc:                  # noqa: BLE001 - shown on the page
        report["warnings"].append(f"The waiting approvals were not sent: {exc}")
    try:
        for row in pull_rows(workspace, base, schema=schema):
            data = row.get("data") or {}
            if isinstance(data, dict):
                log.upsert(data, source="online", online_row=int(row.get("row_id") or 0))
                report["pulled"] += 1
    except Exception as exc:                  # noqa: BLE001 - shown on the page
        report["warnings"].append(f"The online rows were not read: {exc}")
    try:
        from .approvals import ApprovalStore

        report["votes"] = len(approval_online.pull(ApprovalStore(workspace)))
    except Exception as exc:                  # noqa: BLE001 - shown on the page
        report["warnings"].append(f"The online answers were not read: {exc}")
    report["logged"] = log.count()
    return report


__all__ = ["ApprovalLog", "LOG_FILE", "TABLE_NAME", "pull_rows", "push_pending",
           "push_record", "sync"]
