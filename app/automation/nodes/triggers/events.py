"""Triggers that start a run from mail or database rows.

The mailbox work is the tested code in ``app.services.executor``. The database trigger
is a small, read-only SQLite query. Plain Python, no Qt.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ....services import node_config as nc
from ..base import NodeResult
from ..common import NodeInputError, SpecNode, safe_int
from ..legacy import LegacyNode


class EmailTriggerNode(SpecNode):
    """Start with the messages in the project mailbox."""

    type = "email_trigger"
    profile = "email_trigger"
    category = "trigger"

    def validate(self, config, node=None):
        return nc.problems("email_read", nc.ensure_config("email_read", config))

    def execute(self, node, config, context, runtime):
        mailbox = LegacyNode("email_read")
        node = {**node, "type": "email_read"}
        return mailbox.execute(node, nc.ensure_config("email_read", config), context, runtime)


class DatabaseEventTriggerNode(SpecNode):
    """Start with the rows a read-only query returns."""

    type = "db_event"
    profile = "db_event"
    category = "trigger"

    def validate(self, config, node=None):
        problems = []
        if not str(config.get("database") or "").strip():
            problems.append("Enter the database file, for example data/officemind.db.")
        query = str(config.get("query") or "").strip()
        if not query:
            problems.append("Write the query to check.")
        elif not query.lower().lstrip().startswith(("select", "with", "pragma")):
            problems.append("The trigger query must read only (SELECT).")
        return problems

    def execute(self, node, config, context, runtime):
        query = str(config.get("query") or "").strip()
        if not query.lower().lstrip().startswith(("select", "with", "pragma")):
            raise NodeInputError("The trigger query must read only (SELECT).")
        path = Path(str(config.get("database") or "data/officemind.db")).expanduser()
        workspace = getattr(runtime, "workspace", None)
        if not path.is_absolute() and workspace is not None:
            path = Path(workspace.path) / path
        if not path.exists():
            raise NodeInputError(f"The database {path.name} does not exist. Create it with "
                                 f"a database step first.")
        limit = safe_int(config.get("limit", 100), 100, 1, 5000)
        try:
            connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            try:
                rows = [dict(row) for row in connection.execute(query).fetchall()][:limit]
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise NodeInputError(f"The database said: {exc}") from None
        if not rows:
            return NodeResult("skipped", note="The query found no row, so the run stopped here.")
        name = config.get("save_as") or "rows"
        return NodeResult(output={name: rows, "row_count": len(rows)},
                          note=f"Started with {len(rows)} row(s).")


__all__ = ["DatabaseEventTriggerNode", "EmailTriggerNode"]
