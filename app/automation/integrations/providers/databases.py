"""PostgreSQL and MySQL: query, insert and update rows.

The driver is optional, as in the rest of the app: a project without
``psycopg2-binary`` or ``PyMySQL`` gets a clear message instead of a crash.
"""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from ..base import ActionError, ActionSpec, CredentialError, InputField, Integration

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SQL = InputField("sql", "SQL query", "textarea", required=True,
                  default="SELECT * FROM my_table LIMIT 10")
_PARAMS = InputField("params", "Parameters (JSON list)", "json", default="[]",
                     help="Values for %s placeholders: [\"open\", 10].")
_TABLE = InputField("table", "Table", required=True, default="my_table")
_FIELDS = InputField("fields", "Values to write (JSON object)", "json", required=True,
                     default='{"name": "Ada"}')
_WHERE = InputField("where", "Where (JSON object)", "json", default='{"id": 1}',
                    help="Needed for an update, so only the right rows change.")


def _parts(engine: str, address: str) -> dict:
    text = str(address or "").strip()
    if "://" not in text:
        raise ActionError(f"Use a full {engine} address, for example "
                          f"{'postgresql' if engine == 'PostgreSQL' else 'mysql'}://"
                          f"user:password@server:5432/database.")
    parsed = urlparse(text)
    if not parsed.hostname:
        raise ActionError(f"The {engine} address has no server name.")
    return {"host": parsed.hostname, "port": parsed.port or (5432 if engine == "PostgreSQL" else 3306),
            "user": unquote(parsed.username or ""), "password": unquote(parsed.password or ""),
            "database": (parsed.path or "").lstrip("/")}


def _connect(engine: str, address: str, timeout: float = 30):
    """Open a real connection. A test replaces this function."""
    parts = _parts(engine, address)
    if engine == "PostgreSQL":
        try:
            import psycopg2
        except ImportError:
            raise ActionError("PostgreSQL needs the psycopg2-binary package. "
                              "Run: pip install psycopg2-binary") from None
        return psycopg2.connect(host=parts["host"], port=parts["port"],
                                dbname=parts["database"], user=parts["user"],
                                password=parts["password"],
                                connect_timeout=max(1, int(timeout)))
    try:
        import pymysql
    except ImportError:
        raise ActionError("MySQL needs the PyMySQL package. Run: pip install PyMySQL") from None
    return pymysql.connect(host=parts["host"], port=parts["port"],
                           user=parts["user"], password=parts["password"],
                           database=parts["database"], charset="utf8mb4",
                           connect_timeout=max(1, int(timeout)))


def _ident(name) -> str:
    text = str(name or "").strip()
    if not _IDENT.match(text):
        raise ActionError(f"'{text}' is not a table or column name. Use letters, numbers "
                          f"and underscores.")
    return f'"{text}"'


def _object(value, label: str) -> dict:
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value or "{}")
        except ValueError:
            raise ActionError(f"The {label} must be valid JSON.") from None
    if not isinstance(value, dict):
        raise ActionError(f"The {label} must be a JSON object.")
    return value


class _DatabaseIntegration(Integration):
    engine = "PostgreSQL"
    connection_type = "Database"

    def actions(self) -> tuple:
        return (
            ActionSpec("query", "Run query", "Run one SQL query.",
                       (_SQL, _PARAMS), "rows", changes_data=True),
            ActionSpec("insert", "Insert row", "Add one row.",
                       (_TABLE, _FIELDS), "result", changes_data=True),
            ActionSpec("update", "Update rows", "Change the rows that match.",
                       (_TABLE, _FIELDS, _WHERE), "result", changes_data=True),
        )

    def validate_credentials(self, credentials: dict) -> list[str]:
        values = credentials or {}
        return [] if str(values.get("connection") or "").strip() else \
            [f"Connect {self.name} with a full database address."]

    def authenticate(self, credentials: dict) -> dict:
        if not str((credentials or {}).get("connection") or "").strip():
            raise CredentialError(f"Connect {self.name} with a full database address.")
        return dict(credentials or {})

    def execute(self, action, inputs, context, http):
        address = str(context.get("connection") or "").strip()
        if not address:
            raise CredentialError(f"The {self.name} connection has no address.")
        timeout = http.timeout
        connection = _connect(self.engine, address, timeout)
        try:
            cursor = connection.cursor()
            try:
                if action == "query":
                    sql = str(inputs.get("sql") or "").strip()
                    if not sql:
                        raise ActionError("Write the SQL to run.")
                    params = inputs.get("params") or []
                    if not isinstance(params, list):
                        raise ActionError("The parameters must be a JSON list.")
                    cursor.execute(sql, params)
                    columns = [d[0] for d in (cursor.description or [])]
                    rows = []
                    if columns:
                        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
                    changed = cursor.rowcount
                    connection.commit()
                    return {"columns": columns, "rows": rows, "row_count": len(rows),
                            "affected": changed if changed is not None else 0}
                table = _ident(inputs.get("table"))
                fields = _object(inputs.get("fields"), "values")
                if not fields:
                    raise ActionError("Give at least one column and value.")
                columns = ", ".join(_ident(k) for k in fields)
                marks = ", ".join("%s" for _ in fields)
                if action == "insert":
                    cursor.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})",
                                   list(fields.values()))
                    inserted = getattr(cursor, "lastrowid", None)
                    connection.commit()
                    return {"inserted": 1, "id": inserted}
                where = _object(inputs.get("where"), "where")
                if not where:
                    raise ActionError("Add a where condition, so only the right rows change.")
                clause = " AND ".join(f"{_ident(k)} = %s" for k in where)
                sets = ", ".join(f"{_ident(k)} = %s" for k in fields)
                cursor.execute(f"UPDATE {table} SET {sets} WHERE {clause}",
                               list(fields.values()) + list(where.values()))
                changed = cursor.rowcount
                connection.commit()
                return {"updated": changed}
            finally:
                cursor.close()
        finally:
            connection.close()


class PostgreSQLIntegration(_DatabaseIntegration):
    key = "postgresql"
    name = "PostgreSQL"
    description = "Query, insert and update rows in a PostgreSQL database."
    category = "Databases"
    engine = "PostgreSQL"
    color = "#336791"
    glyph = "database"


class MySQLIntegration(_DatabaseIntegration):
    key = "mysql"
    name = "MySQL"
    description = "Query, insert and update rows in a MySQL database."
    category = "Databases"
    engine = "MySQL"
    color = "#00758f"
    glyph = "database"


INTEGRATIONS = (PostgreSQLIntegration(), MySQLIntegration())
