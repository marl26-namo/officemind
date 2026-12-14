"""Word, PDF, Excel and database nodes: real files and rows in a workflow run."""
import tempfile
import unittest
from pathlib import Path

from app.agents.channels import ChannelConfig
from app.data.integrations import CATALOG
from app.services import node_config as nc
from app.services import workflow_ai
from app.services.executor import Executor


class FakeWorkspace:
    """A folder that behaves like the project folder the app opens."""

    def __init__(self, root):
        self.path = Path(root)

    def folder(self, name):
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path


def flow_with(*nodes):
    ids = [n["id"] for n in nodes]
    edges = [{"from": ids[i], "port": 0, "to": ids[i + 1]} for i in range(len(ids) - 1)]
    return {"id": "wf_docs", "name": "Documents", "nodes": list(nodes), "edges": edges}


def run(cfg, kind, workspace, live=True, extra=None):
    start = {"id": "t", "type": "manual", "trigger": True, "config": {"sample": []}}
    step = {"id": "s", "type": kind, "name": "File step", "config": cfg}
    kwargs = {"workspace": workspace, "dry_run": not live}
    kwargs.update(extra or {})
    return Executor(flow_with(start, step), **kwargs)


class NodesExist(unittest.TestCase):
    def test_the_new_nodes_are_in_the_catalog(self):
        for key, profile in (("doc_word", "word"), ("doc_pdf", "pdf"),
                             ("doc_excel", "excel"), ("db_data", "data")):
            self.assertIn(key, CATALOG)
            self.assertEqual(nc.profile_for(key), profile)
            self.assertTrue(nc.default_config(key))

    def test_the_ai_can_name_them_in_plain_words(self):
        self.assertEqual(workflow_ai.node_key("word"), "doc_word")
        self.assertEqual(workflow_ai.node_key("docx"), "doc_word")
        self.assertEqual(workflow_ai.node_key("Word document"), "doc_word")
        self.assertEqual(workflow_ai.node_key("pdf"), "doc_pdf")
        self.assertEqual(workflow_ai.node_key("excel"), "doc_excel")
        self.assertEqual(workflow_ai.node_key("database"), "db_data")

    def test_the_panel_says_what_is_missing(self):
        self.assertIn("file", " ".join(nc.problems("doc_word", {"action": "Read text"})).lower())
        self.assertEqual(nc.problems("doc_word", {"action": "Read text", "path": "a.docx"}), [])
        problems = nc.problems("db_data", {"operation": "Delete rows", "table": "items"})
        self.assertIn("condition", " ".join(problems).lower())
        wrong = nc.problems("db_data", {"operation": "Read rows", "engine": "MySQL",
                                        "connection": "postgresql://mary:pw@db.acme.test/db"})
        self.assertIn("PostgreSQL", " ".join(wrong))
        manual = nc.problems("db_data", {"operation": "Insert row", "table": "items",
                                         "fields": [{"key": "name", "value": "x"}],
                                         "create_mode": "I add the columns"})
        self.assertIn("column", " ".join(manual).lower())


class WordFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FakeWorkspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_read_replace_and_copy(self):
        cfg = {**nc.default_config("doc_word"), "action": "Create document",
               "path": "reports/report.docx", "title": "Weekly report",
               "paragraphs": "First line\nSecond line", "table_headers": "Name, Amount",
               "table_rows": "Power bill, 45000"}
        result = run(cfg, "doc_word", self.workspace).run()
        self.assertEqual(result["status"], "success", result["steps"][-1])
        saved = Path(self.tmp.name) / "documents" / "reports" / "report.docx"
        self.assertTrue(saved.exists())

        read = {**cfg, "action": "Read text"}
        result = run(read, "doc_word", self.workspace).run()
        self.assertEqual(result["status"], "success", result["steps"][-1])
        self.assertIn("Read report.docx", result["steps"][-1]["note"])

        replace = {**cfg, "action": "Replace text", "find": "Weekly", "replace": "Monthly"}
        result = run(replace, "doc_word", self.workspace).run()
        self.assertEqual(result["status"], "success", result["steps"][-1])
        self.assertIn("1 place", result["steps"][-1]["note"])
        from docx import Document
        text = " ".join(p.text for p in Document(str(saved)).paragraphs)
        self.assertIn("Monthly report", text)

        copy = {**nc.default_config("doc_word"), "action": "Copy to folder",
                "source": "reports/report.docx", "destination": "archive/report.docx"}
        result = run(copy, "doc_word", self.workspace).run()
        self.assertEqual(result["status"], "success", result["steps"][-1])
        self.assertTrue((Path(self.tmp.name) / "documents" / "archive" / "report.docx").exists())

    def test_a_test_run_writes_nothing(self):
        cfg = {**nc.default_config("doc_word"), "action": "Create document",
               "path": "draft.docx", "paragraphs": "Hello"}
        result = run(cfg, "doc_word", self.workspace, live=False).run()
        self.assertEqual(result["status"], "success")
        self.assertIn("not changed", result["steps"][-1]["note"])
        self.assertFalse((Path(self.tmp.name) / "documents" / "draft.docx").exists())


class PdfFiles(unittest.TestCase):
    def test_create_read_and_add_a_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            cfg = {**nc.default_config("doc_pdf"), "action": "Create PDF",
                   "path": "notes.pdf", "title": "Notes", "paragraphs": "One"}
            result = run(cfg, "doc_pdf", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertTrue((Path(tmp) / "documents" / "notes.pdf").exists())

            read = {**cfg, "action": "Read text"}
            result = run(read, "doc_pdf", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("1 page", result["steps"][-1]["note"])

            add = {**cfg, "action": "Add page", "title": "More", "paragraphs": "Two"}
            result = run(add, "doc_pdf", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])


class ExcelFiles(unittest.TestCase):
    def test_create_read_append_and_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            cfg = {**nc.default_config("doc_excel"), "action": "Create sheet",
                   "path": "costs.xlsx", "sheet": "Costs", "headers": "Item, Amount",
                   "rows": "Power, 45000"}
            result = run(cfg, "doc_excel", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])

            read = {**cfg, "action": "Read rows"}
            result = run(read, "doc_excel", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("1 row", result["steps"][-1]["note"])

            append = {**cfg, "action": "Append rows", "rows": "Water, 12000"}
            result = run(append, "doc_excel", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])

            update = {**cfg, "action": "Update cells",
                      "cells": [{"cell": "B2", "value": "50000"}]}
            result = run(update, "doc_excel", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("1 cell", result["steps"][-1]["note"])


class DatabaseRows(unittest.TestCase):
    def test_insert_read_update_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            base = nc.default_config("db_data")
            insert = {**base, "operation": "Insert row", "table": "expenses",
                      "fields": [{"key": "item", "value": "Power"},
                                 {"key": "amount", "value": "45000"}]}
            result = run(insert, "db_data", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("Added a row", result["steps"][-1]["note"])

            read = {**base, "operation": "Read rows", "table": "expenses"}
            result = run(read, "db_data", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("1 row", result["steps"][-1]["note"])

            update = {**base, "operation": "Update rows", "table": "expenses",
                      "fields": [{"key": "amount", "value": "50000"}],
                      "where": [{"key": "item", "value": "Power"}]}
            result = run(update, "db_data", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("Updated 1 row", result["steps"][-1]["note"])

            delete = {**base, "operation": "Delete rows", "table": "expenses",
                      "where": [{"key": "item", "value": "Power"}]}
            result = run(delete, "db_data", workspace).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertIn("Deleted 1 row", result["steps"][-1]["note"])

    def test_manual_columns_make_the_table_and_a_sqlite_address_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            import sqlite3
            base = nc.default_config("db_data")
            cfg = {**base, "engine": "SQLite", "connection": "sqlite:///data/team.db",
                   "operation": "Insert row", "table": "people",
                   "create_mode": "I add the columns",
                   "columns": [{"name": "name", "type": "Text"},
                               {"name": "age", "type": "Number"}],
                   "fields": [{"key": "name", "value": "Mary"},
                              {"key": "age", "value": "41"}]}
            result = run(cfg, "db_data", FakeWorkspace(tmp)).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            path = Path(tmp) / "data" / "team.db"
            self.assertTrue(path.exists())
            db = sqlite3.connect(path)
            try:
                kinds = {row[1]: row[2] for row in db.execute("PRAGMA table_info(people)")}
                count = db.execute("SELECT COUNT(*) FROM people").fetchone()[0]
            finally:
                db.close()
            self.assertEqual(kinds, {"name": "TEXT", "age": "REAL"})
            self.assertEqual(count, 1)

    def test_update_without_a_condition_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = nc.default_config("db_data")
            cfg = {**base, "operation": "Update rows", "table": "expenses",
                   "fields": [{"key": "amount", "value": "1"}]}
            result = run(cfg, "db_data", FakeWorkspace(tmp)).run()
            self.assertEqual(result["status"], "error")
            self.assertIn("condition", result["steps"][-1]["note"].lower())

    def test_a_test_run_changes_no_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = nc.default_config("db_data")
            cfg = {**base, "operation": "Insert row", "table": "expenses",
                   "fields": [{"key": "item", "value": "Power"}]}
            result = run(cfg, "db_data", FakeWorkspace(tmp), live=False).run()
            self.assertEqual(result["status"], "success")
            self.assertIn("not done", result["steps"][-1]["note"])


class MailboxInATestRun(unittest.TestCase):
    def test_a_test_run_reads_the_inbox_but_marks_nothing(self):
        start = {"id": "t", "type": "manual", "trigger": True, "config": {"sample": []}}
        read = {"id": "r", "type": "email_read", "name": "Read mail",
                "config": nc.default_config("email_read")}
        seen = {}

        def reader(mail_cfg, **kw):
            seen.update(kw)
            return [{"from": "a@b.test", "subject": "Hello"}]
        result = Executor(flow_with(start, read), dry_run=True, mail=ChannelConfig(),
                          mail_fetch=reader).run()
        self.assertEqual(result["status"], "success")
        self.assertFalse(seen["mark_read"])
        self.assertIn("read 1 message", result["steps"][-1]["note"])


class AgentTools(unittest.TestCase):
    def test_a_live_agent_step_uses_the_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {**nc.default_config("ai_agent"), "agent_id": "ag_sec",
                   "instruction": "Make the weekly report", "use_tools": True}
            calls = []

            def runner(text, provider_id, context):
                calls.append(text)
                return {"reply": "Saved weekly.docx", "steps": [
                    {"tool": "word", "ok": True, "path": "weekly.docx"}]}
            result = run(cfg, "ai_agent", FakeWorkspace(tmp), extra={"agent_runner": runner}).run()
            self.assertEqual(result["status"], "success", result["steps"][-1])
            self.assertEqual(calls, ["Make the weekly report"])
            self.assertIn("1 tool step", result["steps"][-1]["note"])

    def test_a_test_run_never_uses_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {**nc.default_config("ai_agent"), "agent_id": "ag_sec",
                   "instruction": "Make the report", "use_tools": True}
            calls = []
            result = run(cfg, "ai_agent", FakeWorkspace(tmp), live=False,
                         extra={"agent_runner": lambda *a: calls.append(a)}).run()
            self.assertEqual(result["status"], "success")
            self.assertEqual(calls, [])
            self.assertIn("not used", result["steps"][-1]["note"])


if __name__ == "__main__":
    unittest.main()
