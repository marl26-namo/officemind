"""Database change detection: start a workflow when a row changes.

A database trigger does not run a query once. A listener keeps a **cursor** (the
place it reached last time) and asks the table for rows after that place, so an old
row is never processed twice and a restart never re-runs yesterday's orders.

Supported changes:

``New row``            a row with a higher row id (SQLite) or an unseen key.
``Updated row``        a row whose ``watch_column`` (for example ``updated_at``) is
                       newer than the saved value.
``New or updated row`` both of the above. Without a watch column every unseen row
                       counts, so a column change is caught too.
``Column changes``     only rows whose ``watch_column`` changed.
``Deleted row``        a key that was there before and is gone now.

A SQLite file is watched with a read-only connection. A PostgreSQL or MySQL address
(``postgresql://...``, ``mysql://...``) needs its driver (``psycopg`` or ``pymysql``);
when it is missing the listener reports that sentence and keeps the other triggers
running.

Plain Python, no Qt.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

EVENTS = ("New row", "Updated row", "New or updated row", "Deleted row", "Column changes")
KEY_SET_LIMIT = 5000
_SAFE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class WatchError(RuntimeError):
    """A trigger cannot be watched. The sentence is shown to the person."""


def _identifier(name: str) -> str:
    if not _SAFE.match(str(name or "")):
        raise WatchError(f"“{name}” is not a safe table or column name.")
    return str(name)


def _quote(name: str) -> str:
    return '"' + _identifier(name) + '"'


def _json(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(value))


def _load(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def _row_hash(row: dict) -> str:
    return hashlib.sha256(_json(row).encode("utf-8")).hexdigest()[:24]


def _number(text) -> int:
    try:
        return max(1, int(float(str(text).strip())))
    except (TypeError, ValueError):
        return 200


class DatabaseWatcher:
    """Poll every active database trigger and dispatch what changed."""

    def __init__(self, registry, dispatcher, *, store=None, workspace=None, connect=None):
        self.registry = registry
        self.dispatcher = dispatcher
        self.store = store
        self.workspace = workspace
        self.connect = connect
        self._memory: dict[str, str] = {}
        self.last_error = ""

    # -- state -----------------------------------------------------------
    def _cursor(self, key: str) -> str:
        if self.store is not None:
            try:
                return self.store.cursor(key)
            except Exception:                # a busy database keeps its memory copy
                pass
        return self._memory.get(key, "")

    def _save_cursor(self, key: str, value) -> None:
        text = value if isinstance(value, str) else _json(value)
        self._memory[key] = text
        if self.store is not None:
            try:
                self.store.set_cursor(key, text)
            except Exception:
                pass

    # -- polling ---------------------------------------------------------
    def poll(self) -> list[dict]:
        """Check every database trigger once. Returns the events that were sent."""
        sent = []
        self.last_error = ""
        for sub in self.registry.database():
            try:
                sent.extend(self.check(sub))
            except WatchError as exc:
                self.last_error = str(exc)
            except Exception as exc:         # noqa: BLE001 - one table must not stop the rest
                self.last_error = f"{sub.get('flow_name', '')}: {exc}"
        return sent

    def check(self, sub: dict) -> list[dict]:
        """Read one trigger's table and dispatch every new or changed row."""
        config = sub.get("config") or {}
        table = str(config.get("table") or "").strip()
        query = str(config.get("query") or "").strip()
        if not table and not query:
            raise WatchError("Enter the table to watch.")
        event_type = str(config.get("event") or "New row").strip()
        if event_type not in EVENTS:
            event_type = "New row"
        key_column = str(config.get("key_column") or "id").strip()
        watch_column = str(config.get("watch_column") or "").strip()
        limit = _number(config.get("limit", 200))
        cursor_key = f"dbwatch:{sub['id']}"
        state = _load(self._cursor(cursor_key), {}) or {}
        address = self._address(config)
        connection = self._connect(address)
        try:
            if not table:
                return self._check_query(sub, connection, query, state, cursor_key,
                                         limit, address)
            if event_type == "Deleted row":
                return self._check_deleted(sub, connection, table, key_column, config,
                                           state, cursor_key, limit, address)
            return self._check_rows(sub, connection, table, event_type, key_column,
                                    watch_column, config, state, cursor_key, limit,
                                    address, sub.get("config") or {})
        finally:
            try:
                connection.close()
            except Exception:
                pass

    # -- the three modes -------------------------------------------------
    def _check_rows(self, sub, connection, table, event_type, key_column, watch_column,
                    config, state, cursor_key, limit, address, _raw) -> list[dict]:
        quoted = self._quote_table(table, address)
        where = str(config.get("where") or "").strip()
        sql = f"SELECT * FROM {quoted}"
        if where:
            sql += f" WHERE ({where})"
        order = watch_column if (event_type in ("Updated row", "Column changes")
                                 and watch_column) else key_column
        sql += f" ORDER BY {_quote(order)}"
        sql += f" LIMIT {int(limit)}"
        rows = self._fetch(connection, sql)
        sqlite = address.startswith("sqlite")
        events = []
        if not state.get("primed"):
            # The first check only remembers where the table is now: rows that were
            # there before the workflow started are not new work.
            state["primed"] = True
            if event_type in ("Updated row", "Column changes") and watch_column:
                state["watch"] = str(rows[-1].get(watch_column) or "") if rows else ""
            elif event_type == "New row" and sqlite:
                state["key"] = str(rows[-1].get(key_column) or "") if rows else ""
            else:
                seen = []
                for row in rows:
                    seen.append(str(row.get(key_column) or "") or _row_hash(row))
                state["seen"] = seen[-KEY_SET_LIMIT:]
            self._save_cursor(cursor_key, state)
            return []
        if event_type in ("Updated row", "Column changes") and watch_column:
            last = str(state.get("watch") or "")
            fresh = [r for r in rows if str(r.get(watch_column) or "") > last]
            for row in fresh:
                events.append(self._event(sub, table, "updated", row, key_column))
            if fresh:
                state["watch"] = str(fresh[-1].get(watch_column) or last)
        elif event_type == "New row" and sqlite and key_column in (rows[0] if rows else {}):
            # The key order lets a SQLite table be watched without an extra column.
            last = str(state.get("key") or "")
            fresh = [r for r in rows if str(r.get(key_column) or "") > last]
            for row in fresh:
                events.append(self._event(sub, table, "insert", row, key_column))
            if fresh:
                state["key"] = str(fresh[-1].get(key_column) or last)
        else:
            # No cursor column (or every change counts): remember what was seen.
            known = set(state.get("seen") or [])
            fresh = []
            for row in rows:
                digest = str(row.get(key_column) or "") or _row_hash(row)
                if digest in known:
                    continue
                fresh.append((digest, row))
            for digest, row in fresh:
                events.append(self._event(sub, table, "insert", row, key_column))
            state["seen"] = (list(state.get("seen") or [])
                             + [digest for digest, _row in fresh])[-KEY_SET_LIMIT:]
        self._save_cursor(cursor_key, state)
        return [self.dispatcher.dispatch(event) for event in events]

    def _check_deleted(self, sub, connection, table, key_column, config, state,
                       cursor_key, limit, address) -> list[dict]:
        quoted = self._quote_table(table, address)
        where = str(config.get("where") or "").strip()
        sql = f"SELECT {_quote(key_column)} FROM {quoted}"
        if where:
            sql += f" WHERE ({where})"
        sql += f" LIMIT {int(limit) * 10}"
        rows = self._fetch(connection, sql)
        current = [str(row.get(key_column) or "") for row in rows if row.get(key_column) is not None]
        if not state.get("primed"):
            state["primed"] = True
            state["keys"] = current[-KEY_SET_LIMIT:]
            self._save_cursor(cursor_key, state)
            return []
        before = [str(k) for k in state.get("keys") or []]
        gone = [k for k in before if k not in set(current)]
        events = [self.dispatcher.dispatch({
            "source": "database", "table": table, "event_type": "deleted",
            "payload": {"table": table, "key": key, "event": "deleted"},
            "key": f"database:{sub['flow_id']}:{sub['node_id']}:{table}:deleted:{key}",
            "note": f"Row {key} was deleted from {table}.",
        }) for key in gone]
        state["keys"] = current[-KEY_SET_LIMIT:]
        self._save_cursor(cursor_key, state)
        return events

    def _check_query(self, sub, connection, query, state, cursor_key, limit,
                     address) -> list[dict]:
        """Older flows hold a SELECT instead of a table: watch what it returns."""
        if not query.lower().lstrip().startswith(("select", "with", "pragma")):
            raise WatchError("The trigger query must read only (SELECT).")
        rows = self._fetch(connection, query)[:limit]
        known = set(state.get("hashes") or [])
        hashes = [_row_hash(row) for row in rows]
        if not state.get("primed"):
            # The first poll only remembers what is there: old rows are not new work.
            state["primed"] = True
            state["hashes"] = hashes[-KEY_SET_LIMIT:]
            self._save_cursor(cursor_key, state)
            return []
        events = []
        for row, digest in zip(rows, hashes):
            if digest in known:
                continue
            events.append(self.dispatcher.dispatch({
                "source": "database", "table": str(sub.get("key") or "query"),
                "event_type": "insert",
                "payload": {"row": row, "rows": [row], "table": str(sub.get("key") or "")},
                "key": f"database:{sub['flow_id']}:{sub['node_id']}:{digest}",
            }))
        state["hashes"] = hashes[-KEY_SET_LIMIT:]
        self._save_cursor(cursor_key, state)
        return events

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _event(sub: dict, table: str, event_type: str, row: dict, key_column: str) -> dict:
        key = str(row.get(key_column) or _row_hash(row))
        return {"source": "database", "table": table, "event_type": event_type,
                "payload": {"row": row, "rows": [row], "table": table,
                            "event": event_type, "key": key},
                "key": f"database:{sub['flow_id']}:{sub['node_id']}:{table}:{event_type}:{key}",
                "note": f"{event_type} in {table}: {key}"}

    def _address(self, config: dict) -> str:
        text = str(config.get("database") or "").strip() or "data/officemind.db"
        if "://" in text:
            return text
        path = Path(text.replace("sqlite:///", "")).expanduser()
        if not path.is_absolute() and self.workspace is not None:
            path = Path(self.workspace.path) / path
        return f"sqlite://{path}"

    def _quote_table(self, table: str, address: str) -> str:
        parts = [_quote(part) for part in str(table).split(".")]
        return ".".join(parts)

    def _connect(self, address: str):
        if self.connect is not None:
            return self.connect(address)
        if address.startswith("sqlite://"):
            path = address.removeprefix("sqlite://")
            if not Path(path).exists():
                raise WatchError(f"The database {Path(path).name} does not exist.")
            return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        if address.startswith(("postgres://", "postgresql://")):
            try:
                import psycopg            # noqa: F401 - optional dependency
            except ImportError:
                raise WatchError("Watch PostgreSQL after installing psycopg "
                                 "(pip install psycopg).") from None
            return psycopg.connect(address)
        if address.startswith("mysql://"):
            try:
                import pymysql            # noqa: F401 - optional dependency
            except ImportError:
                raise WatchError("Watch MySQL after installing pymysql "
                                 "(pip install pymysql).") from None
            from urllib.parse import urlparse
            url = urlparse(address)
            return pymysql.connect(host=url.hostname or "localhost", port=url.port or 3306,
                                   user=url.username or "", password=url.password or "",
                                   database=(url.path or "/").lstrip("/"))
        raise WatchError("The database address is not a file or a known address.")

    @staticmethod
    def _fetch(connection, sql: str) -> list[dict]:
        cursor = connection.cursor()
        try:
            cursor.execute(sql)
            names = [str(column[0]) for column in cursor.description or []]
            return [dict(zip(names, row)) for row in cursor.fetchall()]
        finally:
            try:
                cursor.close()
            except Exception:
                pass


__all__ = ["DatabaseWatcher", "WatchError", "EVENTS"]
