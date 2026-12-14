"""The approvals table that the workflow admin defines and pushes to the web API.

The admin chooses the table name and its columns in this app. **Push table** sends
the definition to the Next.js project in ``web/`` (on Vercel), which makes the table
in its Postgres database. After that the app only *checks* the online table and
writes the approval rows into it.

The definition is kept in ``settings/approval_schema.json``. Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
import urllib.parse

from . import approval_online
from .approval_table import COLUMNS

DEFAULT_TABLE = "officemind_approvals"
SETTING = "settings/approval_schema.json"
TYPES = ("text", "number", "integer", "boolean", "date", "json")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


class SchemaError(ValueError):
    """The table definition cannot be used. The message is safe to show a person."""


def default_schema() -> dict:
    """The approval columns the app already knows, all as text."""
    return {"name": DEFAULT_TABLE, "key": "id",
            "columns": [{"name": name, "type": "text"} for name in COLUMNS]}


def _clean(schema: dict) -> dict:
    schema = dict(schema or {})
    name = str(schema.get("name") or DEFAULT_TABLE).strip()
    if not _NAME.match(name):
        raise SchemaError("Use letters, numbers and underscores in the table name.")
    key = str(schema.get("key") or "id").strip()
    if not _NAME.match(key):
        raise SchemaError("Use letters, numbers and underscores in the key column.")
    columns = []
    for column in schema.get("columns") or []:
        column = dict(column or {})
        field = str(column.get("name") or "").strip()
        kind = str(column.get("type") or "text").strip().lower()
        if not _NAME.match(field):
            raise SchemaError(f"Bad column name: {field or '(empty)'}.")
        if kind not in TYPES:
            raise SchemaError(f"Bad type for {field}. Use: {', '.join(TYPES)}.")
        columns.append({"name": field, "type": kind})
    if not columns:
        raise SchemaError("Add at least one column.")
    if not any(c["name"] == key for c in columns):
        columns.insert(0, {"name": key, "type": "text"})
    return {"name": name, "key": key, "columns": columns}


def load(workspace) -> dict:
    """The saved definition, or the approval columns when nothing is saved yet."""
    if workspace is None:
        return default_schema()
    try:
        saved = workspace.read_json(SETTING, None)
    except Exception:                    # a damaged file falls back to the defaults
        saved = None
    if not saved:
        return default_schema()
    try:
        return _clean(saved)
    except SchemaError:
        return default_schema()


def save(workspace, schema: dict) -> dict:
    cleaned = _clean(schema)
    if workspace is None:
        raise SchemaError("Open a project before saving the table.")
    workspace.write_json(SETTING, cleaned)
    return cleaned


def parse_columns(text: str) -> list[dict]:
    """``id:text, title:text, amount:number`` as a list of columns."""
    out = []
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        field, _, kind = part.partition(":")
        out.append({"name": field.strip(), "type": (kind.strip() or "text").lower()})
    return out


def columns_text(schema: dict) -> str:
    return ", ".join(f"{c['name']}:{c['type']}" for c in schema.get("columns") or [])


def define(workspace, base: str, schema: dict | None = None) -> dict:
    """Push the definition to the web API, which makes the online table."""
    schema = _clean(schema or load(workspace))
    answer = approval_online.request(
        workspace, base, "POST", "tables",
        body={"name": schema["name"], "key": schema["key"],
              "columns": schema["columns"]})
    return {"schema": schema, **answer}


def check(workspace, base: str, schema: dict | None = None) -> dict:
    """Ask the web API whether the online table is there, with these columns."""
    schema = _clean(schema or load(workspace))
    query = "?" + urllib.parse.urlencode(
        {"columns": ",".join(c["name"] for c in schema["columns"])})
    answer = approval_online.request(
        workspace, base, "GET", f"tables/{schema['name']}", query=query)
    return {"schema": schema, **answer}


def push_row(workspace, base: str, row: dict, schema: dict | None = None) -> dict:
    schema = _clean(schema or load(workspace))
    return approval_online.request(
        workspace, base, "POST", f"tables/{schema['name']}/rows",
        body={"data": row, "key": schema["key"]})


def rows(workspace, base: str, since: int = 0, schema: dict | None = None) -> list[dict]:
    schema = _clean(schema or load(workspace))
    answer = approval_online.request(
        workspace, base, "GET", f"tables/{schema['name']}/rows",
        query=f"?since={int(since)}")
    return list(answer.get("rows") or [])


def describe(schema: dict) -> str:
    schema = _clean(schema)
    return f"{schema['name']} ({len(schema['columns'])} columns, key {schema['key']})"


def json_text(schema: dict) -> str:
    return json.dumps(schema, indent=2)


__all__ = ["DEFAULT_TABLE", "SETTING", "SchemaError", "TYPES", "check", "columns_text",
           "default_schema", "define", "describe", "load", "parse_columns", "push_row",
           "rows", "save"]
