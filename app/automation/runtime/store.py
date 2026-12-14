"""The execution database: a durable queue and a history of every run.

One SQLite file holds three tables:

``executions``
    one row per queued or finished run: the workflow, the input, the status, the
    attempt count, the worker that holds it and the lease that expires if the
    worker dies.
``steps``
    one row per node result, written while the run goes, so the history survives a
    crash.
``schedule_runs``
    one row per scheduled minute that already started, so a restart never runs the
    same minute twice.
``events``
    one row per event a trigger received: the unique key that prevents a duplicate
    run, where it came from, the payload and the run it started.
``cursors``
    the last thing a trigger has seen (a row id, a timestamp, a set of keys or the
    last Message-ID), so a restart never processes old data again.
``subscriptions``
    the triggers of every workflow, for the monitoring screen and for the listeners.

SQLite is used in WAL mode with a busy timeout, so several worker threads can
claim jobs at the same time. A claim is one ``BEGIN IMMEDIATE`` transaction, so
two workers never get the same job.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ...services.datastore import now_iso

ACTIVE = ("queued", "retrying", "running")
FINISHED = ("success", "error", "cancelled", "waiting", "stopped", "timeout")


def _later(seconds: float) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=max(0, seconds))
    return moment.isoformat(timespec="seconds")


def _json(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(value))


def _fresh(moment: str, now: datetime, seconds: float) -> bool:
    """True when one saved ISO time is within ``seconds`` of now."""
    try:
        return (now - datetime.fromisoformat(moment)).total_seconds() <= seconds
    except (TypeError, ValueError):
        return False


def _load(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


class ExecutionStore:
    """A durable queue and run history in one SQLite file."""

    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=30000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS executions (
                    id TEXT PRIMARY KEY,
                    flow_id TEXT DEFAULT '',
                    flow_name TEXT DEFAULT '',
                    mode TEXT DEFAULT 'manual',
                    status TEXT DEFAULT 'queued',
                    payload TEXT DEFAULT '{}',
                    initial TEXT DEFAULT '{}',
                    result TEXT DEFAULT '',
                    error TEXT DEFAULT '',
                    attempts INTEGER DEFAULT 0,
                    max_attempts INTEGER DEFAULT 3,
                    priority INTEGER DEFAULT 0,
                    created TEXT DEFAULT '',
                    started TEXT DEFAULT '',
                    finished TEXT DEFAULT '',
                    next_run TEXT DEFAULT '',
                    worker TEXT DEFAULT '',
                    lease_until TEXT DEFAULT '',
                    cancel INTEGER DEFAULT 0,
                    parent_id TEXT DEFAULT '',
                    start_node TEXT DEFAULT '',
                    start_port INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS executions_queue
                    ON executions(status, next_run, priority, created);
                CREATE TABLE IF NOT EXISTS steps (
                    execution_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    node_id TEXT DEFAULT '',
                    type TEXT DEFAULT '',
                    status TEXT DEFAULT '',
                    input TEXT DEFAULT '',
                    output TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    started TEXT DEFAULT '',
                    duration_ms INTEGER DEFAULT 0,
                    PRIMARY KEY(execution_id, seq)
                );
                CREATE TABLE IF NOT EXISTS schedule_runs (
                    key TEXT PRIMARY KEY,
                    ran TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    key TEXT NOT NULL UNIQUE,
                    source TEXT DEFAULT '',
                    flow_id TEXT DEFAULT '',
                    node_id TEXT DEFAULT '',
                    status TEXT DEFAULT 'received',
                    note TEXT DEFAULT '',
                    payload TEXT DEFAULT '{}',
                    created TEXT DEFAULT '',
                    handled TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS events_created ON events(created);
                CREATE INDEX IF NOT EXISTS events_source ON events(source, created);
                CREATE TABLE IF NOT EXISTS cursors (
                    key TEXT PRIMARY KEY,
                    value TEXT DEFAULT '',
                    updated TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id TEXT PRIMARY KEY,
                    flow_id TEXT DEFAULT '',
                    flow_name TEXT DEFAULT '',
                    node_id TEXT DEFAULT '',
                    kind TEXT DEFAULT '',
                    key TEXT DEFAULT '',
                    status TEXT DEFAULT 'active',
                    detail TEXT DEFAULT '',
                    updated TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS workers (
                    name TEXT PRIMARY KEY,
                    status TEXT DEFAULT 'online',
                    started TEXT DEFAULT '',
                    last_beat TEXT DEFAULT '',
                    jobs INTEGER DEFAULT 0
                );
            """)
            self._ensure_column("executions", "event_id", "TEXT DEFAULT ''")
            # A database made before retry-from-a-failed-step existed gets the columns.
            self._ensure_column("executions", "start_node", "TEXT DEFAULT ''")
            self._ensure_column("executions", "start_port", "INTEGER DEFAULT 0")
            self._conn.commit()

    def _ensure_column(self, table: str, name: str, kind: str) -> None:
        columns = {row["name"] for row in
                   self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if name not in columns:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    # -- queue -----------------------------------------------------------
    def enqueue(self, flow: dict, *, mode: str = "manual", initial: dict | None = None,
                max_attempts: int = 3, priority: int = 0, parent_id: str = "",
                start_node: str = "", start_port: int = 0, event_id: str = "") -> str:
        """Add one run to the queue and return its id.

        ``start_node`` queues a run that starts at one node, for "Retry from the
        failed step". Empty means the run starts at the trigger.
        """
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        moment = now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO executions(id, flow_id, flow_name, mode, status, payload, "
                "initial, attempts, max_attempts, priority, created, next_run, parent_id, "
                "start_node, start_port, event_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, str(flow.get("id") or ""), str(flow.get("name") or ""), mode,
                 "queued", _json(flow), _json(initial or {}), 0,
                 max(1, int(max_attempts)), int(priority), moment, moment, parent_id,
                 str(start_node or ""), int(start_port or 0), str(event_id or "")))
            self._conn.commit()
        return run_id

    def claim(self, worker: str, *, lease_seconds: int = 60) -> dict | None:
        """Take the next due job for one worker, or ``None`` when the queue is empty."""
        moment = now_iso()
        lease = _later(lease_seconds)
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._conn.execute(
                    "SELECT * FROM executions WHERE status IN ('queued','retrying') "
                    "AND next_run <= ? AND cancel = 0 "
                    "ORDER BY priority DESC, created LIMIT 1", (moment,)).fetchone()
                if row is None:
                    self._conn.commit()
                    return None
                self._conn.execute(
                    "UPDATE executions SET status='running', worker=?, "
                    "started=CASE WHEN started='' THEN ? ELSE started END, "
                    "lease_until=?, attempts=attempts+1 WHERE id=?",
                    (worker, moment, lease, row["id"]))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        job = self._row(row)
        job["status"] = "running"
        job["attempts"] = int(row["attempts"]) + 1
        job["worker"] = worker
        job["lease_until"] = lease
        return job

    def heartbeat(self, run_id: str, worker: str, *, lease_seconds: int = 60) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE executions SET lease_until=? WHERE id=? AND worker=? AND status='running'",
                (_later(lease_seconds), run_id, worker))
            self._conn.commit()
            return cur.rowcount > 0

    def finish(self, run_id: str, result: dict) -> None:
        """Save the final result of a run."""
        status = str(result.get("status") or "success")
        if status not in FINISHED:
            status = "success"
        with self._lock:
            self._conn.execute(
                "UPDATE executions SET status=?, result=?, error=?, finished=?, "
                "lease_until='' WHERE id=?",
                (status, _json(result), str(result.get("error") or ""), now_iso(), run_id))
            self._conn.commit()

    def fail(self, run_id: str, error: str, *, retry_delay: float = 0) -> str:
        """Mark a failed attempt. Returns ``retrying`` or ``error``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT attempts, max_attempts FROM executions WHERE id=?", (run_id,)).fetchone()
            if row is None:
                return "error"
            if int(row["attempts"]) < int(row["max_attempts"]):
                self._conn.execute(
                    "UPDATE executions SET status='retrying', error=?, next_run=?, "
                    "worker='', lease_until='' WHERE id=?",
                    (error, _later(retry_delay), run_id))
                self._conn.commit()
                return "retrying"
            self._conn.execute(
                "UPDATE executions SET status='error', error=?, finished=?, "
                "worker='', lease_until='' WHERE id=?",
                (error, now_iso(), run_id))
            self._conn.commit()
            return "error"

    def cancel(self, run_id: str) -> bool:
        """Ask a running job to stop, or cancel a job that has not started."""
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM executions WHERE id=?", (run_id,)).fetchone()
            if row is None:
                return False
            if row["status"] in ("queued", "retrying"):
                self._conn.execute(
                    "UPDATE executions SET status='cancelled', cancel=1, finished=? WHERE id=?",
                    (now_iso(), run_id))
            elif row["status"] == "running":
                self._conn.execute("UPDATE executions SET cancel=1 WHERE id=?", (run_id,))
            else:
                return False
            self._conn.commit()
            return True

    def cancel_requested(self, run_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT cancel FROM executions WHERE id=?", (run_id,)).fetchone()
            return bool(row and row["cancel"])

    def recover(self) -> int:
        """Put jobs whose worker died back in the queue (or fail them)."""
        moment = now_iso()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, attempts, max_attempts FROM executions "
                "WHERE status='running' AND lease_until != '' AND lease_until < ?",
                (moment,)).fetchall()
            for row in rows:
                if int(row["attempts"]) < int(row["max_attempts"]):
                    self._conn.execute(
                        "UPDATE executions SET status='retrying', next_run=?, worker='', "
                        "lease_until='' WHERE id=?", (moment, row["id"]))
                else:
                    self._conn.execute(
                        "UPDATE executions SET status='error', finished=?, worker='', "
                        "lease_until='', error=CASE WHEN error='' THEN 'The worker "
                        "stopped before the run finished.' ELSE error END WHERE id=?",
                        (now_iso(), row["id"]))
            self._conn.commit()
            return len(rows)

    # -- reading ---------------------------------------------------------
    def get(self, run_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM executions WHERE id=?", (run_id,)).fetchone()
        return self._row(row) if row else None

    def list(self, *, limit: int = 50, status: str = "") -> list[dict]:
        sql = "SELECT * FROM executions"
        args: list = []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        sql += " ORDER BY created DESC LIMIT ?"
        args.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [self._row(row) for row in rows]

    def steps(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM steps WHERE execution_id=? ORDER BY seq", (run_id,)).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["input"] = _load(item.get("input"), {})
            item["output"] = _load(item.get("output"), None)
            out.append(item)
        return out

    def add_step(self, run_id: str, step: dict) -> None:
        with self._lock:
            seq = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM steps WHERE execution_id=?",
                (run_id,)).fetchone()[0]
            self._conn.execute(
                "INSERT INTO steps(execution_id, seq, node_id, type, status, input, "
                "output, note, started, duration_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run_id, seq, str(step.get("node_id") or ""), str(step.get("type") or ""),
                 str(step.get("status") or ""), _json(step.get("input") or {}),
                 _json(step.get("output")), str(step.get("note") or ""),
                 str(step.get("started") or ""), int(step.get("duration_ms") or 0)))
            self._conn.commit()

    # -- workers ----------------------------------------------------------
    def register_worker(self, name: str) -> None:
        """Mark one worker online. Called when its thread starts."""
        moment = now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO workers(name, status, started, last_beat, jobs) "
                "VALUES(?, 'online', ?, ?, 0) "
                "ON CONFLICT(name) DO UPDATE SET status='online', started=excluded.started, "
                "last_beat=excluded.last_beat", (str(name), moment, moment))
            self._conn.commit()

    def worker_beat(self, name: str) -> None:
        """Say that one worker is alive. The queue does not use this; people do."""
        with self._lock:
            self._conn.execute(
                "UPDATE workers SET status='online', last_beat=? WHERE name=?",
                (now_iso(), str(name)))
            self._conn.commit()

    def retire_worker(self, name: str) -> None:
        """Mark one worker offline after a clean stop."""
        with self._lock:
            self._conn.execute(
                "UPDATE workers SET status='stopped', last_beat=? WHERE name=?",
                (now_iso(), str(name)))
            self._conn.commit()

    def workers(self, stale_after: float = 15.0) -> list[dict]:
        """Every known worker, with its live job count and whether it is online."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM workers ORDER BY name").fetchall()
            running = {row["worker"]: int(row["n"]) for row in self._conn.execute(
                "SELECT worker, COUNT(*) AS n FROM executions "
                "WHERE status='running' GROUP BY worker").fetchall()}
        now = datetime.now(timezone.utc)
        out = []
        for row in rows:
            item = dict(row)
            item["running"] = running.get(item["name"], 0)
            item["online"] = item.get("status") == "online" and _fresh(
                item.get("last_beat") or "", now, stale_after)
            out.append(item)
        return out

    def stats(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM executions GROUP BY status").fetchall()
        counts = {row["status"]: int(row["n"]) for row in rows}
        counts["total"] = sum(counts.values())
        return counts

    # -- events, cursors and subscriptions -------------------------------
    def record_event(self, key: str, *, source: str = "", payload=None,
                     note: str = "") -> str | None:
        """Save one received event. Returns the event id, or ``None`` for a duplicate.

        ``key`` is unique in the database, so a webhook that retries a request or a
        poller that reads the same row twice never starts a second run.
        """
        event_id = f"ev_{uuid.uuid4().hex[:12]}"
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO events(id, key, source, status, note, payload, created) "
                "VALUES(?,?,?,?,?,?,?)",
                (event_id, str(key), source, "received", str(note or ""),
                 _json(payload or {}), now_iso()))
            self._conn.commit()
            return event_id if cur.rowcount > 0 else None

    def finish_event(self, event_id: str, status: str, *, flow_id: str = "",
                     node_id: str = "", note: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE events SET status=?, flow_id=?, node_id=?, note=?, handled=? WHERE id=?",
                (str(status), str(flow_id or ""), str(node_id or ""), str(note or ""),
                 now_iso(), event_id))
            self._conn.commit()

    def events(self, *, limit: int = 50, source: str = "") -> list[dict]:
        sql = "SELECT * FROM events"
        args: list = []
        if source:
            sql += " WHERE source=?"
            args.append(source)
        sql += " ORDER BY created DESC LIMIT ?"
        args.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["payload"] = _load(item.get("payload"), {})
            out.append(item)
        return out

    def event_counts(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM events GROUP BY status").fetchall()
        counts = {row["status"]: int(row["n"]) for row in rows}
        counts["total"] = sum(counts.values())
        return counts

    def cursor(self, key: str) -> str:
        """The saved place for one listener; an empty string the first time."""
        with self._lock:
            row = self._conn.execute("SELECT value FROM cursors WHERE key=?",
                                     (str(key),)).fetchone()
        return str(row["value"]) if row is not None else ""

    def set_cursor(self, key: str, value) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO cursors(key, value, updated) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                (str(key), str(value), now_iso()))
            self._conn.commit()

    def save_subscriptions(self, items: list[dict]) -> None:
        """Replace the saved trigger list (it is rebuilt from the workflows)."""
        moment = now_iso()
        with self._lock:
            self._conn.execute("DELETE FROM subscriptions")
            for item in items:
                self._conn.execute(
                    "INSERT OR REPLACE INTO subscriptions(id, flow_id, flow_name, node_id, "
                    "kind, key, status, detail, updated) VALUES(?,?,?,?,?,?,?,?,?)",
                    (str(item.get("id") or ""), str(item.get("flow_id") or ""),
                     str(item.get("flow_name") or ""), str(item.get("node_id") or ""),
                     str(item.get("kind") or ""), str(item.get("key") or ""),
                     str(item.get("status") or "active"), str(item.get("detail") or ""),
                     moment))
            self._conn.commit()

    def subscriptions(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM subscriptions ORDER BY flow_name, node_id").fetchall()
        return [dict(row) for row in rows]

    def schedule_once(self, key: str) -> bool:
        """True the first time a scheduled minute is seen, False after that."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO schedule_runs(key, ran) VALUES(?,?)", (key, now_iso()))
            self._conn.commit()
            return cur.rowcount > 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row(row) -> dict:
        item = dict(row)
        item["payload"] = _load(item.get("payload"), {})
        item["initial"] = _load(item.get("initial"), {})
        item["result"] = _load(item.get("result"), None)
        item["cancel"] = bool(item.get("cancel"))
        return item
