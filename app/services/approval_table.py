"""One approvals table, shared by every agent, in the database the person chose.

The workflow writes each approval request to this table and reads the decisions
back from it. So the table is the place in the middle: an approval email arrives,
the person clicks Approve, the table gets the new status, and the workflow goes on.

Supported places:

* PostgreSQL (driver ``psycopg2``);
* MySQL (driver ``PyMySQL``);
* SQLite file (on this computer or on a shared drive);
* Google Sheets (through a saved Google Sheets integration);
* a spreadsheet saved as a CSV file (on this computer or on a shared drive).

The table is made automatically when it does not exist, with the columns the app
needs. All agents use the same table, so one database serves the whole project.

Plain Python, no Qt.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SETTING_PREFIX = "approvals_table."
DEFAULT_TABLE = "officemind_approvals"
DEFAULT_TAB = "Approvals"
PASSWORD_SECRET = "approvals_password"
DEFAULT_PORTS = {"PostgreSQL": 5432, "MySQL": 3306}
ENGINES = ("Off", "PostgreSQL", "MySQL", "SQLite", "Google Sheets", "Spreadsheet (CSV file)")
SHEETS_ENDPOINT = "https://sheets.googleapis.com/v4/spreadsheets"

# The columns of the shared table. The order is also the CSV and Sheets order.
COLUMNS = (
    "id", "flow_id", "flow_name", "run_id", "node_id", "title", "message", "mode",
    "status", "approvers", "current_approver", "decided_by", "decided_at", "comment",
    "due", "on_timeout", "escalated_to", "resumed", "created", "updated", "context",
)
_TEXT_COLUMNS = ("message", "approvers", "comment", "context")
# A push of a waiting request must never overwrite these: a person may already
# have answered in the database.
DECISION_COLUMNS = ("status", "decided_by", "decided_at", "comment")


class ApprovalTableError(RuntimeError):
    """The table could not be used. The message is safe to show a person."""


@dataclass
class ApprovalTableConfig:
    """Where the shared approvals table lives, and how to reach it."""

    engine: str = "Off"
    host: str = ""
    port: int = 5432
    database: str = ""
    user: str = ""
    table: str = DEFAULT_TABLE
    file: str = ""
    sheet_integration: str = ""
    sheet_tab: str = DEFAULT_TAB
    connection: str = field(default="", repr=False)      # the address a person pastes
    password: str = field(default="", repr=False)
    workspace: object = field(default=None, repr=False)   # where the integrations live

    KEYS = ("engine", "host", "port", "database", "user", "table", "file",
            "sheet_integration", "sheet_tab")

    def __post_init__(self) -> None:
        try:
            self.apply_connection()
        except ValueError:
            pass                     # problems() explains a bad address to the person

    # -- settings ---------------------------------------------------------
    @classmethod
    def load(cls, store, workspace=None) -> "ApprovalTableConfig":
        cfg = cls()
        for key in cls.KEYS:
            raw = store.get_setting(f"{SETTING_PREFIX}{key}", "")
            if raw == "":
                continue
            default = getattr(cfg, key)
            setattr(cfg, key, int(raw) if isinstance(default, int) else raw)
        cfg.password = _saved_password(workspace)
        cfg.workspace = workspace
        return cfg

    @classmethod
    def from_workspace(cls, workspace) -> "ApprovalTableConfig":
        """Where this project keeps its approvals table.

        The Database node that is marked for approvals wins. An older project keeps
        the settings it saved before, so nothing that already works stops working.
        """
        if workspace is None:
            return cls()
        try:
            from_node = cls._from_database_node(workspace)
        except Exception:                     # a damaged flow must not stop approvals
            from_node = None
        if from_node is not None:
            return from_node
        try:
            from ..agents.store import OrgStore
            database = Path(workspace.path) / "agents" / "agents.db"
            store = OrgStore(database) if database.exists() else OrgStore(":memory:")
        except Exception:                     # a project with no staff file yet
            return cls()
        try:
            return cls.load(store, workspace=workspace)
        finally:
            store.close()

    @classmethod
    def _from_database_node(cls, workspace) -> "ApprovalTableConfig | None":
        """The Database node in a workflow that holds the shared approvals table."""
        stems = workspace.flow_stems() if hasattr(workspace, "flow_stems") else []
        for stem in stems:
            try:
                flow = workspace.load_flow(stem)
            except Exception:             # one damaged workflow must not hide the others
                continue
            for node in flow.get("nodes") or []:
                cfg = config_of_node(node, workspace)
                if cfg is not None and cfg.enabled and not cfg.problems():
                    return cfg
        return None

    def save(self, store) -> None:
        self.apply_connection()
        self.port = int(self.port or DEFAULT_PORTS.get(self.engine, 5432))
        self.table = _safe_name(self.table) or DEFAULT_TABLE
        for key in self.KEYS:
            store.set_setting(f"{SETTING_PREFIX}{key}", str(getattr(self, key)))

    def save_password(self, workspace) -> None:
        """Keep the database password in the project, encrypted."""
        if workspace is None:
            raise ValueError("Open a project before saving the table password.")
        from ..agents.channels import ChannelSecrets
        ChannelSecrets(workspace).save({PASSWORD_SECRET: self.password})

    # -- questions --------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return str(self.engine or "").strip() not in ("", "Off")

    @property
    def is_sql(self) -> bool:
        return self.engine in ("PostgreSQL", "MySQL", "SQLite")

    @property
    def is_csv(self) -> bool:
        return self.engine.startswith("Spreadsheet")

    @property
    def is_sheets(self) -> bool:
        return self.engine == "Google Sheets"

    @property
    def ready(self) -> bool:
        return self.enabled and not self.problems()

    def problems(self) -> list[str]:
        """What still stops the table from working, in words a person can act on."""
        if not self.enabled:
            return ["Choose where to keep the approvals table."]
        out = []
        if self.engine in ("PostgreSQL", "MySQL"):
            parts = split_url(self.connection) if self.connection.strip() else {}
            if self.connection.strip() and not parts:
                out.append("Paste a full address, for example "
                           "postgresql://user:password@server:5432/database.")
            wanted = "postgresql" if self.engine == "PostgreSQL" else "mysql"
            if parts and parts.get("scheme") not in (None, wanted):
                other = "PostgreSQL" if parts["scheme"] == "postgresql" else "MySQL"
                out.append(f"That address is for {other}. Choose {other} above.")
            if not (parts.get("host") or self.host.strip()):
                out.append(f"Type the {self.engine} server name.")
            if not (parts.get("database") or self.database.strip()):
                out.append("Type the database name.")
            if not (parts.get("user") or self.user.strip()):
                out.append("Type the database user.")
            if not (parts.get("password") or self.password):
                out.append("Type the database password in the address.")
        elif self.engine == "SQLite" or self.is_csv:
            if not self.file.strip():
                out.append("Choose the database file or the CSV file.")
        elif self.is_sheets:
            if not self.sheet_integration.strip():
                out.append("Choose the Google Sheets integration.")
        if self.is_sql and not _safe_name(self.table):
            out.append("Use letters, numbers and underscores in the table name.")
        return out

    def apply_connection(self) -> None:
        """Read the pasted address (a URL or a file path) into the saved fields."""
        text = str(self.connection or "").strip()
        if not text or not self.enabled:
            return
        parts = split_url(text)
        if self.engine in ("SQLite", "Spreadsheet (CSV file)"):
            if parts and parts.get("scheme") not in ("sqlite", None):
                raise ValueError("A SQLite or CSV table needs a file name, for example "
                                 "sqlite:///data/approvals.db.")
            self.file = str(parts.get("file") or text)
            return
        if self.is_sheets:
            return                              # the spreadsheet link lives on the integration
        if not parts or parts.get("scheme") not in ("postgresql", "mysql"):
            raise ValueError("Paste a full address, for example "
                             "postgresql://user:password@server:5432/database.")
        wanted = "postgresql" if self.engine == "PostgreSQL" else "mysql"
        if parts["scheme"] != wanted:
            other = "PostgreSQL" if parts["scheme"] == "postgresql" else "MySQL"
            raise ValueError(f"That address is for {other}. Choose {other} above.")
        self.host = parts["host"]
        self.port = int(parts.get("port") or DEFAULT_PORTS.get(self.engine, 5432))
        self.database = parts.get("database", "")
        self.user = parts.get("user", "")
        if parts.get("password") and parts["password"] != "****":
            self.password = parts["password"]

    def target(self) -> dict:
        """Host, port, database, user and password, from the address when one is set."""
        parts = split_url(self.connection) if self.connection.strip() else {}
        if parts.get("host"):
            return {"host": parts["host"],
                    "port": int(parts.get("port") or DEFAULT_PORTS.get(self.engine, 5432)),
                    "database": parts.get("database", ""),
                    "user": parts.get("user", ""),
                    "password": parts.get("password") or self.password}
        return {"host": self.host,
                "port": int(self.port or DEFAULT_PORTS.get(self.engine, 5432)),
                "database": self.database, "user": self.user, "password": self.password}

    def connection_url(self, mask: bool = True) -> str:
        """The address to show a person. The password stays hidden unless ``mask`` is False."""
        if self.connection.strip():
            return _mask_url(self.connection) if mask else self.connection
        if self.engine in ("SQLite", "Spreadsheet (CSV file)"):
            return self.file
        if self.engine in ("PostgreSQL", "MySQL") and (self.host or self.database):
            scheme = "postgresql" if self.engine == "PostgreSQL" else "mysql"
            auth = ""
            if self.user:
                secret = "****" if (mask and self.password) else urllib.parse.quote(self.password or "")
                auth = (f"{urllib.parse.quote(self.user)}:{secret}@" if secret
                        else f"{urllib.parse.quote(self.user)}@")
            return f"{scheme}://{auth}{self.host}:{self.port}/{self.database}"
        return ""

    def describe(self) -> str:
        if not self.enabled:
            return "not set"
        if self.is_sql:
            parts = split_url(self.connection) if self.connection.strip() else {}
            where = (self.file if self.engine == "SQLite"
                     else f"{parts.get('host') or self.host}/{parts.get('database') or self.database}")
            return f"{self.engine} — {_safe_name(self.table) or DEFAULT_TABLE} at {where}"
        if self.is_csv:
            return f"CSV file — {self.file}"
        return f"Google Sheets — tab {self.sheet_tab or DEFAULT_TAB}"


def config_of_node(node: dict, workspace=None) -> "ApprovalTableConfig | None":
    """The approvals table in one Database node, or None when the node has no tick.

    A run uses this to read the database type and the pasted address from the node
    before the first step, so the table exists when the workflow needs it.
    """
    node = node or {}
    if str(node.get("type") or "") != "db_data":
        return None
    saved = node.get("config") or {}
    if not saved.get("approvals"):
        return None
    cfg = ApprovalTableConfig(engine=str(saved.get("engine") or "SQLite"),
                              connection=str(saved.get("connection") or ""),
                              table=str(saved.get("approvals_table") or DEFAULT_TABLE),
                              sheet_integration=str(saved.get("sheet_integration") or ""),
                              workspace=workspace)
    if cfg.engine in ("SQLite", "Spreadsheet (CSV file)") and cfg.file:
        path = Path(cfg.file)
        if not path.is_absolute() and workspace is not None:
            cfg.file = str(Path(workspace.path) / path)
    return cfg


def _saved_password(workspace) -> str:
    if workspace is None:
        return ""
    try:
        from ..agents.channels import ChannelSecrets
        return str(ChannelSecrets(workspace).get(PASSWORD_SECRET) or "")
    except Exception:                         # no project key yet
        return ""


def _safe_name(value: str) -> str:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", text) else ""


def split_url(text: str) -> dict:
    """The parts of an address such as ``postgresql://user:pass@server:5432/database``."""
    text = str(text or "").strip()
    found = re.match(r"^(postgresql|postgres|mysql|sqlite|sqlite3)://", text, re.IGNORECASE)
    if not found:
        return {}
    scheme = found.group(1).lower()
    if scheme in ("sqlite", "sqlite3"):
        path = urllib.parse.unquote(text[found.end():])
        if re.match(r"^/[A-Za-z]:", path):        # sqlite:///C:/data/app.db
            path = path[1:]
        return {"scheme": "sqlite", "file": path}
    parsed = urllib.parse.urlsplit(text)
    if not parsed.hostname:
        return {}
    try:
        port = parsed.port
    except ValueError:
        port = None
    engine = "PostgreSQL" if scheme.startswith("post") else "MySQL"
    return {
        "scheme": "postgresql" if scheme.startswith("post") else "mysql",
        "host": parsed.hostname or "",
        "port": int(port or DEFAULT_PORTS.get(engine, 5432)),
        "database": urllib.parse.unquote(parsed.path.lstrip("/")),
        "user": urllib.parse.unquote(parsed.username or ""),
        "password": urllib.parse.unquote(parsed.password or ""),
    }


def _mask_url(text: str) -> str:
    """The address with the password replaced by ****."""
    parts = split_url(text)
    if not parts.get("host"):
        return text
    user = urllib.parse.quote(parts.get("user", ""))
    secret = "****" if parts.get("password") else ""
    auth = (f"{user}:{secret}@" if secret else (f"{user}@" if user else ""))
    return f"{parts['scheme']}://{auth}{parts['host']}:{parts['port']}/{parts.get('database', '')}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ row shape
def row_of(record: dict) -> dict:
    """One approval record as a flat table row (all values are text)."""
    steps = record.get("steps") or []
    pending = next((s for s in steps if s.get("status") == "pending"), {})
    decided = next((s for s in steps if s.get("status") not in ("", "pending")), {})
    by = record.get("decided_by") or " ".join(
        part for part in (decided.get("employee"), decided.get("email")) if part)
    row = {
        "id": record.get("id", ""),
        "flow_id": record.get("flow_id", ""),
        "flow_name": record.get("flow", ""),
        "run_id": record.get("run_id", ""),
        "node_id": record.get("node_id", ""),
        "title": record.get("title", ""),
        "message": record.get("message", ""),
        "mode": record.get("mode", ""),
        "status": record.get("status", ""),
        "approvers": json.dumps(steps, ensure_ascii=False),
        "current_approver": (" ".join(part for part in (
            pending.get("employee"), f"<{pending.get('email')}>" if pending.get("email") else "")
            if part)) if pending else "",
        "decided_by": by,
        "decided_at": record.get("decided_at") or decided.get("decided", ""),
        "comment": record.get("comment") or decided.get("comment", ""),
        "due": record.get("due", ""),
        "on_timeout": record.get("on_timeout", ""),
        "escalated_to": record.get("escalated_to", ""),
        "resumed": record.get("resumed", ""),
        "created": record.get("created", ""),
        "updated": record.get("modified") or _now(),
        "context": json.dumps(record.get("context") or {}, ensure_ascii=False),
    }
    return {key: ("" if row.get(key) is None else str(row.get(key))) for key in COLUMNS}


def decision_of_row(row: dict) -> dict:
    """The part of a table row that matters for a decision made outside the app."""
    return {
        "id": str(row.get("id") or "").strip(),
        "status": str(row.get("status") or "").strip().lower(),
        "decided_by": str(row.get("decided_by") or "").strip(),
        "comment": str(row.get("comment") or "").strip(),
    }


# ------------------------------------------------------------------ SQL side
def _ddl(cfg: ApprovalTableConfig) -> list[str]:
    table = _safe_name(cfg.table) or DEFAULT_TABLE
    text = "TEXT"
    ident = "VARCHAR(64)"
    columns = ",\n  ".join(
        f"{name} {ident if name == 'id' else text}" for name in COLUMNS)
    primary = f"PRIMARY KEY (id)" if cfg.engine != "MySQL" else ""
    statement = f"CREATE TABLE IF NOT EXISTS {table} (\n  {columns}"
    if primary:
        statement += f",\n  {primary}"
    if cfg.engine == "MySQL":
        statement += ",\n  PRIMARY KEY (id),\n  KEY idx_approvals_status (status)"
    statement += "\n)"
    if cfg.engine == "MySQL":
        statement += " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
    out = [statement]
    if cfg.engine == "PostgreSQL":
        out.append(f"CREATE INDEX IF NOT EXISTS {table}_status_idx ON {table} (status)")
    return out


def _driver_message(engine: str) -> str:
    if engine == "PostgreSQL":
        return ("The PostgreSQL driver is not installed. Run: pip install psycopg2-binary")
    return "The MySQL driver is not installed. Run: pip install PyMySQL"


def _connect(cfg: ApprovalTableConfig):
    """A DB-API connection, opened through the driver of the chosen engine."""
    if cfg.engine == "SQLite":
        path = Path(cfg.file).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(str(path), timeout=15)
    if cfg.engine == "PostgreSQL":
        try:
            import psycopg2                        # noqa: PLC0415 - optional driver
        except ImportError as exc:
            raise ApprovalTableError(_driver_message(cfg.engine)) from exc
        parts = cfg.target()
        try:
            return psycopg2.connect(host=parts["host"], port=int(parts["port"] or 5432),
                                    dbname=parts["database"], user=parts["user"],
                                    password=parts["password"], connect_timeout=10)
        except Exception as exc:                   # noqa: BLE001 - driver errors vary
            raise ApprovalTableError(f"PostgreSQL was not reached: {exc}") from exc
    if cfg.engine == "MySQL":
        try:
            import pymysql                       # noqa: PLC0415 - optional driver
        except ImportError as exc:
            raise ApprovalTableError(_driver_message(cfg.engine)) from exc
        parts = cfg.target()
        try:
            return pymysql.connect(host=parts["host"], port=int(parts["port"] or 3306),
                                   database=parts["database"], user=parts["user"],
                                   password=parts["password"], charset="utf8mb4",
                                   connect_timeout=10, autocommit=True)
        except Exception as exc:                   # noqa: BLE001
            raise ApprovalTableError(f"MySQL was not reached: {exc}") from exc
    raise ApprovalTableError("Choose PostgreSQL, MySQL, SQLite, Google Sheets or a CSV file.")


def _placeholder(engine: str) -> str:
    return "?" if engine == "SQLite" else "%s"


def _upsert_sql(cfg: ApprovalTableConfig, keep_decision: bool = False) -> str:
    """The statement that writes one row.

    ``keep_decision`` leaves the answer columns of an existing row alone, so a
    waiting request that is saved again cannot erase a decision from the table.
    """
    table = _safe_name(cfg.table) or DEFAULT_TABLE
    mark = _placeholder(cfg.engine)
    placeholders = ", ".join(mark for _ in COLUMNS)
    changed = [name for name in COLUMNS if name != "id"
               and not (keep_decision and name in DECISION_COLUMNS)]
    if not changed:
        return ""
    updates = ", ".join(f"{name}=excluded.{name}" for name in changed)
    if cfg.engine == "MySQL":
        updates = ", ".join(f"{name}=VALUES({name})" for name in changed)
        return (f"INSERT INTO {table} ({', '.join(COLUMNS)}) VALUES ({placeholders}) "
                f"ON DUPLICATE KEY UPDATE {updates}")
    return (f"INSERT INTO {table} ({', '.join(COLUMNS)}) VALUES ({placeholders}) "
            f"ON CONFLICT (id) DO UPDATE SET {updates}")


def _sql_rows(cfg: ApprovalTableConfig) -> list[dict]:
    connection = _connect(cfg)
    try:
        cursor = connection.cursor()
        table = _safe_name(cfg.table) or DEFAULT_TABLE
        cursor.execute(f"SELECT {', '.join(COLUMNS)} FROM {table}")
        rows = cursor.fetchall()
        return [{name: ("" if value is None else str(value)) for name, value in zip(COLUMNS, row)}
                for row in rows]
    finally:
        connection.close()


def _sql_upsert(cfg: ApprovalTableConfig, row: dict, keep_decision: bool = False) -> None:
    statement = _upsert_sql(cfg, keep_decision=keep_decision)
    connection = _connect(cfg)
    try:
        cursor = connection.cursor()
        cursor.execute(statement, tuple(row.get(name, "") for name in COLUMNS))
        connection.commit()
    finally:
        connection.close()


def _sql_ensure(cfg: ApprovalTableConfig) -> None:
    connection = _connect(cfg)
    try:
        cursor = connection.cursor()
        for statement in _ddl(cfg):
            cursor.execute(statement)
        connection.commit()
    finally:
        connection.close()


# ------------------------------------------------------------------ CSV side
def _csv_path(cfg: ApprovalTableConfig) -> Path:
    return Path(cfg.file).expanduser()


def _csv_rows(cfg: ApprovalTableConfig) -> list[dict]:
    path = _csv_path(cfg)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return [{name: str(row.get(name) or "") for name in COLUMNS}
                for row in reader]


def _csv_write(cfg: ApprovalTableConfig, rows: list[dict]) -> None:
    path = _csv_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in COLUMNS})


def _csv_ensure(cfg: ApprovalTableConfig) -> None:
    path = _csv_path(cfg)
    if not path.exists() or path.stat().st_size == 0:
        _csv_write(cfg, [])


def _keep_decision(old: dict, row: dict) -> dict:
    """A waiting push keeps the answer that is already in the file."""
    if str(row.get("status") or "") != "pending":
        return row
    if str(old.get("status") or "") in ("approved", "rejected", "expired"):
        return {**row, **{name: old.get(name, "") for name in DECISION_COLUMNS}}
    return row


def _csv_upsert(cfg: ApprovalTableConfig, row: dict) -> None:
    rows = _csv_rows(cfg)
    for index, old in enumerate(rows):
        if old.get("id") == row.get("id"):
            rows[index] = _keep_decision(old, row)
            break
    else:
        rows.append(row)
    _csv_write(cfg, rows)


# -------------------------------------------------------------- Sheets side
def spreadsheet_id(value: str) -> str:
    """The ID inside a Google Sheets link, or the ID itself."""
    text = str(value or "").strip()
    found = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", text)
    if found:
        return found.group(1)
    return text.split("?")[0].split("#")[0].strip("/ ")


def _sheet_integration(cfg: ApprovalTableConfig) -> dict:
    """The saved Google Sheets integration, so no token is copied by hand."""
    if not cfg.sheet_integration:
        raise ApprovalTableError("Choose the Google Sheets integration first.")
    if cfg.workspace is None:
        raise ApprovalTableError("Open a project before using a Google Sheet for approvals.")
    from .integrations import IntegrationStore, WorkspaceJson
    store = IntegrationStore(WorkspaceJson(cfg.workspace, "integrations/custom.json"))
    record = store.get(cfg.sheet_integration)
    if not record:
        raise ApprovalTableError("The chosen Google Sheets integration was not found.")
    return record


def _sheet_config(cfg: ApprovalTableConfig) -> tuple[str, dict]:
    record = _sheet_integration(cfg)
    config = record.get("config") or {}
    sheet = spreadsheet_id(config.get("url", ""))
    if not sheet:
        raise ApprovalTableError("Add the spreadsheet link on the Google Sheets integration.")
    return sheet, config


def _sheet_token(config: dict) -> str:
    from . import google_sign_in
    try:
        return google_sign_in.access_token(config)
    except google_sign_in.GoogleSignInError as exc:
        raise ApprovalTableError(f"Google sign-in failed: {exc}") from exc


def _sheet_request(method: str, url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
               "User-Agent": "OfficeMind"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:      # noqa: S310
            raw = answer.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", errors="replace")
        raise ApprovalTableError(f"Google Sheets HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ApprovalTableError(f"Google Sheets: {exc}") from exc
    try:
        return json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return {}


def _sheet_range(cfg: ApprovalTableConfig, cells: str) -> str:
    tab = urllib.parse.quote(str(cfg.sheet_tab or DEFAULT_TAB))
    return f"{tab}!{cells}"


def _sheet_rows(cfg: ApprovalTableConfig) -> list[dict]:
    sheet, config = _sheet_config(cfg)
    token = _sheet_token(config)
    url = (f"{SHEETS_ENDPOINT}/{sheet}/values/{_sheet_range(cfg, 'A1:U100000')}"
           "?majorDimension=ROWS")
    values = _sheet_request("GET", url, token).get("values") or []
    out = []
    for values_row in values[1:]:                    # row 1 is the header
        padded = list(values_row) + [""] * (len(COLUMNS) - len(values_row))
        out.append({name: str(padded[index]) for index, name in enumerate(COLUMNS)})
    return out


def _sheet_ensure(cfg: ApprovalTableConfig) -> None:
    sheet, config = _sheet_config(cfg)
    token = _sheet_token(config)
    url = f"{SHEETS_ENDPOINT}/{sheet}/values/{_sheet_range(cfg, 'A1:U1')}"
    values = _sheet_request("GET", url, token).get("values") or []
    if values and str(values[0][0]).strip().lower() == "id":
        return
    body = {"values": [list(COLUMNS)], "majorDimension": "ROWS"}
    _sheet_request("PUT", f"{url}?valueInputOption=RAW", token, body)


def _sheet_upsert(cfg: ApprovalTableConfig, row: dict) -> None:
    sheet, config = _sheet_config(cfg)
    token = _sheet_token(config)
    rows = _sheet_rows(cfg)
    values = [row.get(name, "") for name in COLUMNS]
    index = next((i for i, old in enumerate(rows) if old.get("id") == row.get("id")), None)
    if index is None:
        url = (f"{SHEETS_ENDPOINT}/{sheet}/values/{_sheet_range(cfg, 'A1')}"
               ":append?valueInputOption=RAW")
        _sheet_request("POST", url, token,
                       {"values": [values], "majorDimension": "ROWS"})
        return
    line = index + 2                                  # +1 header, +1 starts at 1
    kept = _keep_decision(rows[index], row)
    values = [kept.get(name, "") for name in COLUMNS]
    url = (f"{SHEETS_ENDPOINT}/{sheet}/values/{_sheet_range(cfg, f'A{line}:U{line}')}"
           "?valueInputOption=RAW")
    _sheet_request("PUT", url, token, {"values": [values], "majorDimension": "ROWS"})


# ------------------------------------------------------------------ public
def ensure_table(cfg: ApprovalTableConfig) -> str:
    """Create the table and its columns when they do not exist yet."""
    if not cfg.ready:
        raise ApprovalTableError(" ".join(cfg.problems()) or "The approvals table is not set up.")
    if cfg.is_csv:
        _csv_ensure(cfg)
        return f"The CSV approvals table is ready at {cfg.file}."
    if cfg.is_sheets:
        _sheet_ensure(cfg)
        return "The Google Sheets approvals table is ready."
    _sql_ensure(cfg)
    return f"The {cfg.engine} approvals table '{cfg.table}' is ready."


def push(cfg: ApprovalTableConfig, record: dict) -> None:
    """Write one approval to the table (insert or update)."""
    ensure_table(cfg)
    row = row_of(record)
    if cfg.is_csv:
        _csv_upsert(cfg, row)
    elif cfg.is_sheets:
        _sheet_upsert(cfg, row)
    else:
        _sql_upsert(cfg, row, keep_decision=str(record.get("status") or "") == "pending")


def fetch_rows(cfg: ApprovalTableConfig) -> list[dict]:
    """Every row of the table, as plain dicts."""
    ensure_table(cfg)
    if cfg.is_csv:
        return _csv_rows(cfg)
    if cfg.is_sheets:
        return _sheet_rows(cfg)
    return _sql_rows(cfg)


def fetch_decisions(cfg: ApprovalTableConfig) -> list[dict]:
    """Only the rows that carry an answer, so a tick does not read the whole table."""
    ensure_table(cfg)
    if cfg.is_csv or cfg.is_sheets:
        rows = _csv_rows(cfg) if cfg.is_csv else _sheet_rows(cfg)
        return [row for row in rows if str(row.get("status") or "") in
                ("approved", "rejected", "expired")]
    table = _safe_name(cfg.table) or DEFAULT_TABLE
    mark = _placeholder(cfg.engine)
    connection = _connect(cfg)
    try:
        cursor = connection.cursor()
        cursor.execute(f"SELECT {', '.join(COLUMNS)} FROM {table} "
                       f"WHERE status IN ({mark}, {mark}, {mark})",
                       ("approved", "rejected", "expired"))
        return [{name: ("" if value is None else str(value)) for name, value in zip(COLUMNS, row)}
                for row in cursor.fetchall()]
    finally:
        connection.close()


def count_rows(cfg: ApprovalTableConfig) -> int:
    return len(fetch_rows(cfg))
