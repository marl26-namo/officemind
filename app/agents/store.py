"""SQLite-backed organisation store: staff, agents, requests, outbox, audit.

One shared connection guarded by a lock, so the UI thread, the webhook server,
the mail poller and the dispatcher can all use the same store safely.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from .routines import normalize_routines

EMAIL_RE = re.compile(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+")
CHANNELS = ("email", "whatsapp", "both")

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, position TEXT NOT NULL,
  department TEXT NOT NULL DEFAULT '', email TEXT UNIQUE, phone TEXT UNIQUE,
  manager_id TEXT, channel TEXT NOT NULL DEFAULT 'email',
  routines TEXT NOT NULL DEFAULT '[]', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS agents(
  id TEXT PRIMARY KEY, employee_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, workflows TEXT NOT NULL,
  created TEXT NOT NULL, ai_provider_id TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS leave_balances(
  employee_id TEXT NOT NULL, leave_type TEXT NOT NULL, days REAL NOT NULL,
  PRIMARY KEY(employee_id, leave_type));
CREATE TABLE IF NOT EXISTS leave_records(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER, employee_id TEXT NOT NULL,
  leave_type TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, days REAL NOT NULL);
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, requester_id TEXT NOT NULL,
  agent_id TEXT, workflow_id TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL,
  step_index INTEGER NOT NULL DEFAULT 0, approver_id TEXT, trail TEXT NOT NULL DEFAULT '[]',
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS requests_status ON requests(status, approver_id);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, channel TEXT NOT NULL,
  address TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL,
  attachments TEXT NOT NULL DEFAULT '[]', request_id INTEGER,
  status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, sent TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, request_id INTEGER, detail TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS seen_messages(
  channel TEXT NOT NULL, external_id TEXT NOT NULL, PRIMARY KEY(channel, external_id));
CREATE TABLE IF NOT EXISTS conversations(
  employee_id TEXT PRIMARY KEY, state TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class ValidationError(ValueError):
    """Raised for bad admin input; the message is safe to show in the UI."""


def normalize_email(value: str | None) -> str:
    return (value or "").strip().lower()


def normalize_phone(value: str | None) -> str:
    """Digits only, international form without '+' or '00' prefix."""
    digits = re.sub(r"\D", "", value or "")
    return digits[2:] if digits.startswith("00") else digits


class OrgStore:
    def __init__(self, path: str | Path = ":memory:", clock: Callable[[], datetime] | None = None):
        self.path = str(path)
        self.clock = clock or datetime.now
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.attachments_dir = (Path(self.path).parent / "attachments"
                                if self.path != ":memory:" else Path("attachments"))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(agents)")}
        if "ai_provider_id" not in columns:      # databases made before AI providers were custom
            self._db.execute("ALTER TABLE agents ADD COLUMN ai_provider_id TEXT NOT NULL DEFAULT ''")
        emp_columns = {row["name"] for row in self._db.execute("PRAGMA table_info(employees)")}
        if "routines" not in emp_columns:        # databases made before routines were added
            self._db.execute("ALTER TABLE employees ADD COLUMN routines TEXT NOT NULL DEFAULT '[]'")

    # ---------------------------------------------------------- plumbing
    def now(self) -> datetime:
        return self.clock()

    def stamp(self) -> str:
        return self.now().isoformat(timespec="seconds")

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._db
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    def _run(self, sql: str, args: tuple = ()) -> int:
        with self.tx() as db:
            return db.execute(sql, args).lastrowid or 0

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------- settings
    def get_setting(self, key: str, default: str = "") -> str:
        row = self._one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self._run("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ---------------------------------------------------------- employees
    def _check_employee(self, emp_id: str | None, name: str, position: str, email: str,
                        phone: str, manager_id: str | None, channel: str) -> None:
        if not name.strip():
            raise ValidationError("Enter the employee's name.")
        if not position.strip():
            raise ValidationError("Enter the employee's position.")
        if not email and not phone:
            raise ValidationError("An employee needs an email address or a phone number.")
        if email and not EMAIL_RE.fullmatch(email):
            raise ValidationError("That email address doesn't look valid.")
        if phone and not 7 <= len(phone) <= 15:
            raise ValidationError("Enter the phone number with its country code (7-15 digits).")
        if channel not in CHANNELS:
            raise ValidationError("Choose email, WhatsApp or both.")
        if channel in ("email", "both") and not email:
            raise ValidationError("This channel needs an email address.")
        if channel in ("whatsapp", "both") and not phone:
            raise ValidationError("This channel needs a phone number.")
        if email:
            other = self._one("SELECT id FROM employees WHERE email=?", (email,))
            if other and other["id"] != emp_id:
                raise ValidationError("Another employee already uses that email address.")
        if phone:
            other = self._one("SELECT id FROM employees WHERE phone=?", (phone,))
            if other and other["id"] != emp_id:
                raise ValidationError("Another employee already uses that phone number.")
        if manager_id:
            if not self.get_employee(manager_id):
                raise ValidationError("The chosen manager no longer exists.")
            if emp_id:
                seen, cursor = set(), manager_id
                while cursor:
                    if cursor == emp_id or cursor in seen:
                        raise ValidationError("That reporting line would create a loop.")
                    seen.add(cursor)
                    parent = self.get_employee(cursor)
                    cursor = parent["manager_id"] if parent else None

    def save_employee(self, *, name: str, position: str, department: str = "", email: str = "",
                      phone: str = "", manager_id: str | None = None, channel: str = "email",
                      emp_id: str | None = None, annual_leave_days: float | None = None,
                      routines: list[dict] | None = None) -> str:
        name, position, department = name.strip(), position.strip(), department.strip()
        email, phone = normalize_email(email), normalize_phone(phone)
        manager_id = manager_id or None
        self._check_employee(emp_id, name, position, email, phone, manager_id, channel)
        stored = None if routines is None else json.dumps(normalize_routines(routines))
        with self.tx() as db:
            if emp_id and self.get_employee(emp_id):
                db.execute("UPDATE employees SET name=?,position=?,department=?,email=?,phone=?,"
                           "manager_id=?,channel=? WHERE id=?",
                           (name, position, department, email or None, phone or None,
                            manager_id, channel, emp_id))
                if stored is not None:
                    db.execute("UPDATE employees SET routines=? WHERE id=?", (stored, emp_id))
            else:
                emp_id = uuid.uuid4().hex[:10]
                db.execute("INSERT INTO employees(id,name,position,department,email,phone,"
                           "manager_id,channel,routines) VALUES(?,?,?,?,?,?,?,?,?)",
                           (emp_id, name, position, department, email or None, phone or None,
                            manager_id, channel, stored or "[]"))
        if annual_leave_days is not None:
            self.set_balance(emp_id, "annual", annual_leave_days)
        return emp_id

    @staticmethod
    def _employee(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row:
            row["routines"] = normalize_routines(row.get("routines"))
        return row

    def get_employee(self, emp_id: str | None) -> dict[str, Any] | None:
        return self._employee(self._one("SELECT * FROM employees WHERE id=?", (emp_id,))
                              if emp_id else None)

    def list_employees(self, active_only: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM employees" + (" WHERE active=1" if active_only else "")
        return [self._employee(r) for r in self._all(sql + " ORDER BY name COLLATE NOCASE")]

    def remove_employee(self, emp_id: str) -> None:
        """Delete a person; their reports move up to their manager."""
        emp = self.get_employee(emp_id)
        if not emp:
            return
        busy = self._one("SELECT COUNT(*) n FROM requests WHERE status IN "
                         "('pending','collecting') AND (requester_id=? OR approver_id=?)",
                         (emp_id, emp_id))
        if busy and busy["n"]:
            raise ValidationError("This person has open requests. Resolve or cancel them first.")
        with self.tx() as db:
            db.execute("UPDATE employees SET manager_id=? WHERE manager_id=?",
                       (emp["manager_id"], emp_id))
            db.execute("DELETE FROM agents WHERE employee_id=?", (emp_id,))
            db.execute("DELETE FROM leave_balances WHERE employee_id=?", (emp_id,))
            db.execute("DELETE FROM conversations WHERE employee_id=?", (emp_id,))
            db.execute("DELETE FROM employees WHERE id=?", (emp_id,))
        self.audit("admin", "employee_removed", detail=emp["name"])

    def find_by_email(self, email: str) -> dict[str, Any] | None:
        email = normalize_email(email)
        return (self._employee(self._one("SELECT * FROM employees WHERE email=? AND active=1", (email,)))
                if email else None)

    def find_by_phone(self, phone: str) -> dict[str, Any] | None:
        digits = normalize_phone(phone)
        if not digits:
            return None
        return self._employee(self._one("SELECT * FROM employees WHERE phone=? AND active=1", (digits,)))

    def find_by_channel(self, channel: str, address: str) -> dict[str, Any] | None:
        return self.find_by_email(address) if channel == "email" else self.find_by_phone(address)

    def manager_of(self, emp: dict[str, Any]) -> dict[str, Any] | None:
        return self.get_employee(emp.get("manager_id"))

    def chain_up(self, emp: dict[str, Any]) -> list[dict[str, Any]]:
        out, seen, cursor = [], {emp["id"]}, self.manager_of(emp)
        while cursor and cursor["id"] not in seen:
            out.append(cursor)
            seen.add(cursor["id"])
            cursor = self.manager_of(cursor)
        return out

    # ---------------------------------------------------------- agents
    def create_agent(self, employee_id: str, role: str, workflows: list[dict[str, Any]],
                     name: str | None = None, ai_provider_id: str = "") -> str:
        emp = self.get_employee(employee_id)
        if not emp:
            raise ValidationError("Choose an employee for this agent.")
        if self.agent_for(employee_id):
            raise ValidationError(f"{emp['name']} already has an agent.")
        if not role.strip():
            raise ValidationError("Choose a role for the agent.")
        agent_id = uuid.uuid4().hex[:10]
        self._run("INSERT INTO agents(id,employee_id,name,role,enabled,workflows,created,ai_provider_id) "
                  "VALUES(?,?,?,?,1,?,?,?)",
                  (agent_id, employee_id, (name or f"{role.strip()} Agent").strip(),
                   role.strip(), json.dumps(workflows), self.stamp(), ai_provider_id or ""))
        self.audit("admin", "agent_created", detail=f"{role} agent for {emp['name']}")
        return agent_id

    @staticmethod
    def _agent(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row:
            row["workflows"] = json.loads(row["workflows"])
            row["enabled"] = bool(row["enabled"])
        return row

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        return self._agent(self._one("SELECT * FROM agents WHERE id=?", (agent_id,)))

    def agent_for(self, employee_id: str) -> dict[str, Any] | None:
        return self._agent(self._one("SELECT * FROM agents WHERE employee_id=?", (employee_id,)))

    def list_agents(self) -> list[dict[str, Any]]:
        return [self._agent(r) for r in self._all("SELECT * FROM agents ORDER BY name COLLATE NOCASE")]

    def set_agent_ai_provider(self, agent_id: str, ai_provider_id: str) -> None:
        """Link an agent to one of the person's custom AI provider integrations ('' = none)."""
        self._run("UPDATE agents SET ai_provider_id=? WHERE id=?", (ai_provider_id or "", agent_id))

    def set_agent_enabled(self, agent_id: str, enabled: bool) -> None:
        self._run("UPDATE agents SET enabled=? WHERE id=?", (int(enabled), agent_id))

    def set_workflows(self, agent_id: str, workflows: list[dict[str, Any]]) -> None:
        self._run("UPDATE agents SET workflows=? WHERE id=?", (json.dumps(workflows), agent_id))

    def delete_agent(self, agent_id: str) -> None:
        self._run("DELETE FROM agents WHERE id=?", (agent_id,))

    # ---------------------------------------------------------- leave
    def set_balance(self, employee_id: str, leave_type: str, days: float) -> None:
        if days < 0:
            raise ValidationError("Leave days can't be negative.")
        self._run("INSERT INTO leave_balances(employee_id,leave_type,days) VALUES(?,?,?) "
                  "ON CONFLICT(employee_id,leave_type) DO UPDATE SET days=excluded.days",
                  (employee_id, leave_type, float(days)))

    def balance(self, employee_id: str, leave_type: str) -> float | None:
        """Remaining days, or None when this leave type isn't tracked."""
        row = self._one("SELECT days FROM leave_balances WHERE employee_id=? AND leave_type=?",
                        (employee_id, leave_type))
        return row["days"] if row else None

    def balances(self, employee_id: str) -> dict[str, float]:
        return {r["leave_type"]: r["days"] for r in
                self._all("SELECT leave_type,days FROM leave_balances WHERE employee_id=?",
                          (employee_id,))}

    def record_leave(self, request_id: int, employee_id: str, leave_type: str,
                     start: str, end: str, days: float) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO leave_records(request_id,employee_id,leave_type,start,end,days)"
                       " VALUES(?,?,?,?,?,?)", (request_id, employee_id, leave_type, start, end, days))
            db.execute("UPDATE leave_balances SET days=days-? WHERE employee_id=? AND leave_type=?",
                       (days, employee_id, leave_type))

    def leave_overlapping(self, employee_id: str, start: str, end: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM leave_records WHERE employee_id=? AND start<=? AND end>=?",
                         (employee_id, end, start))

    def on_leave(self, employee_id: str, day: str) -> bool:
        return self.leave_overlapping(employee_id, day, day) is not None

    # ---------------------------------------------------------- requests
    def create_request(self, kind: str, requester_id: str, agent_id: str | None,
                       workflow_id: str, payload: dict[str, Any], status: str = "collecting") -> int:
        stamp = self.stamp()
        return self._run("INSERT INTO requests(kind,requester_id,agent_id,workflow_id,payload,"
                         "status,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                         (kind, requester_id, agent_id, workflow_id, json.dumps(payload),
                          status, stamp, stamp))

    @staticmethod
    def _request(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row:
            row["payload"] = json.loads(row["payload"])
            row["trail"] = json.loads(row["trail"])
        return row

    def get_request(self, request_id: int) -> dict[str, Any] | None:
        return self._request(self._one("SELECT * FROM requests WHERE id=?", (request_id,)))

    def save_request(self, req: dict[str, Any]) -> None:
        self._run("UPDATE requests SET payload=?,status=?,step_index=?,approver_id=?,trail=?,"
                  "updated=? WHERE id=?",
                  (json.dumps(req["payload"]), req["status"], req["step_index"],
                   req.get("approver_id"), json.dumps(req["trail"]), self.stamp(), req["id"]))

    def list_requests(self, status: str | None = None, approver_id: str | None = None,
                      requester_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        clauses, args = [], []
        for column, value in (("status", status), ("approver_id", approver_id),
                              ("requester_id", requester_id)):
            if value:
                clauses.append(f"{column}=?")
                args.append(value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._all(f"SELECT * FROM requests{where} ORDER BY id DESC LIMIT ?", (*args, limit))
        return [self._request(r) for r in rows]

    # ---------------------------------------------------------- conversations
    def get_conversation(self, employee_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM conversations WHERE employee_id=?", (employee_id,))
        if not row:
            return None
        state = json.loads(row["state"])
        state["_updated"] = row["updated"]
        return state

    def set_conversation(self, employee_id: str, state: dict[str, Any] | None) -> None:
        if state is None:
            self._run("DELETE FROM conversations WHERE employee_id=?", (employee_id,))
        else:
            self._run("INSERT INTO conversations(employee_id,state,updated) VALUES(?,?,?) "
                      "ON CONFLICT(employee_id) DO UPDATE SET state=excluded.state,"
                      "updated=excluded.updated", (employee_id, json.dumps(state), self.stamp()))

    # ---------------------------------------------------------- outbox / audit / dedupe
    def enqueue(self, employee_id: str | None, channel: str, address: str, body: str,
                subject: str = "", attachments: list[str] | None = None,
                request_id: int | None = None) -> int:
        stamp = self.stamp()
        return self._run("INSERT INTO outbox(employee_id,channel,address,subject,body,attachments,"
                         "request_id,next_attempt,created) VALUES(?,?,?,?,?,?,?,?,?)",
                         (employee_id, channel, address, subject, body,
                          json.dumps(attachments or []), request_id, stamp, stamp))

    def due_outbox(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM outbox WHERE status='pending' AND next_attempt<=? "
                         "ORDER BY id LIMIT ?", (self.stamp(), limit))
        for row in rows:
            row["attachments"] = json.loads(row["attachments"])
        return rows

    def list_outbox(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (limit,))

    def mark_sent(self, outbox_id: int) -> None:
        self._run("UPDATE outbox SET status='sent',sent=?,attempts=attempts+1,error='' WHERE id=?",
                  (self.stamp(), outbox_id))

    def mark_failed(self, outbox_id: int, error: str, retry_at: str | None) -> None:
        self._run("UPDATE outbox SET status=?,attempts=attempts+1,error=?,next_attempt=? WHERE id=?",
                  ("pending" if retry_at else "failed", error[:300], retry_at or self.stamp(),
                   outbox_id))

    def audit(self, actor: str, action: str, request_id: int | None = None, detail: str = "") -> None:
        self._run("INSERT INTO audit(ts,actor,action,request_id,detail) VALUES(?,?,?,?,?)",
                  (self.stamp(), actor, action, request_id, detail[:500]))

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))

    def mark_seen(self, channel: str, external_id: str) -> bool:
        """True the first time an external message id is seen (webhooks retry)."""
        with self.tx() as db:
            cur = db.execute("INSERT OR IGNORE INTO seen_messages VALUES(?,?)", (channel, external_id))
            return cur.rowcount == 1
