"""The shared approvals table: create it, write to it, read a decision back."""
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from app.agents.channels import ChannelConfig
from app.services import node_config as nc
from app.services.approval_table import (
    ApprovalTableConfig, count_rows, ensure_table, fetch_rows, push, row_of,
)
from app.services.approvals import ApprovalStore, decision_email, send_decision_email
from app.services.executor import Executor


class FakeWorkspace:
    """The project folder, with the three methods the stores use."""

    def __init__(self, root):
        self.path = Path(root)

    def folder(self, name):
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_json(self, relative, data):
        target = self.path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def read_json(self, relative, default=None):
        target = self.path / relative
        return json.loads(target.read_text(encoding="utf-8")) if target.exists() else default

    def flow_stems(self):
        return sorted(p.stem for p in (self.path / "workflows").glob("*.flow"))

    def load_flow(self, stem):
        return self.read_json(f"workflows/{stem}.flow")


def owner(agent_id):
    return {"id": "emp_dir", "name": "Mary", "email": "mary@acme.test"}


def sqlite_config(folder) -> ApprovalTableConfig:
    return ApprovalTableConfig(engine="SQLite", file=str(Path(folder) / "approvals.db"),
                               table="officemind_approvals")


class TableSchema(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_table_is_made_with_all_columns(self):
        cfg = sqlite_config(self.tmp.name)
        note = ensure_table(cfg)
        self.assertIn("officemind_approvals", note)
        self.assertEqual(count_rows(cfg), 0)
        import sqlite3
        db = sqlite3.connect(cfg.file)
        try:
            columns = {row[1] for row in db.execute("PRAGMA table_info(officemind_approvals)")}
        finally:
            db.close()
        for name in ("id", "status", "approvers", "decided_by", "decided_at", "due"):
            self.assertIn(name, columns)

    def test_a_row_is_written_once_and_updated(self):
        cfg = sqlite_config(self.tmp.name)
        record = {"id": "ap_1", "title": "Buy paper", "flow": "Office", "status": "pending",
                  "message": "Please review", "mode": "Any one approver",
                  "steps": [{"employee": "Mary", "email": "mary@acme.test", "status": "pending"}],
                  "created": "2026-12-11T08:00:00+00:00"}
        push(cfg, record)
        record["status"] = "approved"
        record["decided_by"] = "mary@acme.test"
        record["steps"][0]["status"] = "approved"
        push(cfg, record)
        rows = fetch_rows(cfg)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "approved")
        self.assertEqual(rows[0]["current_approver"], "")

    def test_a_csv_spreadsheet_keeps_the_same_shape(self):
        cfg = ApprovalTableConfig(engine="Spreadsheet (CSV file)",
                                  file=str(Path(self.tmp.name) / "approvals.csv"))
        push(cfg, {"id": "ap_2", "title": "Leave", "status": "pending"})
        push(cfg, {"id": "ap_3", "title": "Invoice", "status": "pending"})
        rows = fetch_rows(cfg)
        self.assertEqual([row["id"] for row in rows], ["ap_2", "ap_3"])
        header = (Path(cfg.file).read_text(encoding="utf-8").splitlines()[0])
        self.assertIn("decided_by", header)
        self.assertIn("approvers", header)


class ConnectionAddress(unittest.TestCase):
    """A pasted address fills the parts, and the password stays hidden."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_postgres_address_fills_the_parts(self):
        cfg = ApprovalTableConfig(
            engine="PostgreSQL",
            connection="postgresql://mary:p%40ss@db.acme.test:5433/officemind")
        self.assertEqual(cfg.host, "db.acme.test")
        self.assertEqual(cfg.port, 5433)
        self.assertEqual(cfg.database, "officemind")
        self.assertEqual(cfg.user, "mary")
        self.assertEqual(cfg.password, "p@ss")
        self.assertEqual(cfg.problems(), [])
        self.assertIn("****", cfg.connection_url())
        self.assertNotIn("p@ss", cfg.connection_url())

    def test_a_sqlite_address_makes_the_table(self):
        target = Path(self.tmp.name) / "approvals.db"
        cfg = ApprovalTableConfig(engine="SQLite", connection=f"sqlite://{target}")
        self.assertEqual(cfg.file, str(target))
        ensure_table(cfg)
        self.assertTrue(target.exists())

    def test_the_wrong_type_in_the_address_is_reported(self):
        cfg = ApprovalTableConfig(engine="MySQL",
                                  connection="postgresql://mary:pw@db.acme.test:5432/officemind")
        self.assertTrue(any("PostgreSQL" in problem for problem in cfg.problems()))


class DatabaseNodeHoldsTheTable(unittest.TestCase):
    """The Database node sets where approvals are kept, not a Settings page."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)

    def node(self, **config):
        self.workspace.write_json("workflows/office.flow", {"nodes": [
            {"id": "d1", "type": "db_data", "name": "Database",
             "config": {"engine": "SQLite", "connection": "data/approvals.db",
                        "approvals": True, "approvals_table": "team_approvals", **config}}]})

    def test_a_ticked_database_node_is_the_approvals_table(self):
        self.node()
        cfg = ApprovalTableConfig.from_workspace(self.workspace)
        self.assertEqual(cfg.engine, "SQLite")
        self.assertEqual(cfg.table, "team_approvals")
        self.assertEqual(Path(cfg.file), Path(self.tmp.name) / "data" / "approvals.db")
        self.assertTrue(cfg.ready)
        ensure_table(cfg)
        self.assertTrue((Path(self.tmp.name) / "data" / "approvals.db").exists())

    def test_a_node_without_the_tick_is_not_used(self):
        self.node(approvals=False)
        cfg = ApprovalTableConfig.from_workspace(self.workspace)
        self.assertFalse(cfg.enabled)

    def test_an_online_address_is_used_as_pasted(self):
        self.node(engine="PostgreSQL",
                  connection="postgresql://mary:pw@db.acme.test:5432/officemind")
        cfg = ApprovalTableConfig.from_workspace(self.workspace)
        self.assertEqual(cfg.engine, "PostgreSQL")
        self.assertEqual(cfg.host, "db.acme.test")
        self.assertEqual(cfg.database, "officemind")
        self.assertEqual(cfg.problems(), [])


class TheRunReadsTheDatabaseNode(unittest.TestCase):
    """A live run reads the Database node, makes the table, and each step sees it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)

    def flow(self, extra=None):
        nodes = [
            {"id": "t", "type": "manual", "trigger": True, "config": {"sample": []}},
            {"id": "d1", "type": "db_data", "name": "Database",
             "config": {**nc.default_config("db_data"), "engine": "SQLite",
                        "connection": "data/approvals.db", "approvals": True,
                        "approvals_table": "team_approvals", "operation": "Read rows",
                        "table": "people"}},
        ]
        if extra:
            nodes.append(extra)
        return {"id": "wf", "name": "Office", "nodes": nodes,
                "edges": [{"from": "t", "port": 0, "to": "d1"}]}

    def test_a_live_run_makes_the_table_and_tells_each_step(self):
        seen = {}
        Executor(self.flow(), dry_run=False, workspace=self.workspace,
                 approvals=ApprovalStore(self.workspace),
                 on_step=lambda step: seen.update(step.get("context") or {})).run()
        self.assertEqual(seen["database"]["engine"], "SQLite")
        self.assertEqual(seen["database"]["table"], "team_approvals")
        self.assertTrue(seen["database"]["ready"], seen["database"])
        self.assertTrue((Path(self.tmp.name) / "data" / "approvals.db").exists())

    def test_an_agent_step_reads_the_database_details(self):
        agent = {"id": "g", "type": "ai_agent", "name": "AI",
                 "config": {**nc.default_config("ai_agent"), "agent_id": "ag_sec",
                            "instruction": "Write the report", "use_tools": True}}
        flow = self.flow(agent)
        flow["edges"] = [{"from": "t", "port": 0, "to": "g"}]
        texts = []
        Executor(flow, dry_run=False, workspace=self.workspace,
                 approvals=ApprovalStore(self.workspace),
                 agent_runner=lambda text, provider, context: (
                     texts.append(text), {"reply": "Done", "steps": []})[1]).run()
        self.assertIn("SQLite", texts[0])
        self.assertIn("team_approvals", texts[0])


class EmailDecisionInTheTable(unittest.TestCase):
    """An answer to the approval email writes the decision to the shared table."""

    def test_a_reply_writes_the_approved_row(self):
        from app.services.auto_runner import AutoRunner

        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            workspace.write_json("workflows/office.flow", {"nodes": [
                {"id": "d1", "type": "db_data",
                 "config": {"engine": "SQLite", "connection": "data/approvals.db",
                            "approvals": True, "approvals_table": "team_approvals"}}]})
            store = ApprovalStore(workspace)
            record = store.create(flow_id="wf1", flow_name="Office", run_id="r1",
                                  node_id="n1", config={"approvers": ["ag_dir"]},
                                  owner_lookup=owner)
            self.assertEqual([row["id"] for row in fetch_rows(store.table)], [record["id"]])
            mail = ChannelConfig(imap_host="imap.test", imap_user="bot@acme.test",
                                 secrets={"imap_password": "x"})
            runner = AutoRunner(workspace, mail=mail, approvals=store,
                                mail_fetch=lambda cfg, **kw: [{
                                    "from": "mary@acme.test",
                                    "subject": f"APPROVE {record['id']}", "text": ""}])
            result = {"notes": []}
            runner.check_approval_replies(result)
            rows = fetch_rows(store.table)
            self.assertEqual(rows[0]["status"], "approved")
            self.assertEqual(rows[0]["decided_by"], "mary@acme.test")
            self.assertTrue(any("approvals table" in note for note in result["notes"]), result)


class AnswerButtons(unittest.TestCase):
    """The email buttons write the answer to the table, and the run goes on from there."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)

    def flow(self):
        return {"id": "wf_click", "name": "Click flow", "nodes": [
            {"id": "d", "type": "db_data",
             "config": {"engine": "SQLite", "connection": "data/approvals.db",
                        "approvals": True, "approvals_table": "team_approvals"}},
            {"id": "a", "type": "approval", "name": "Approve",
             "config": {**nc.default_config("approval"), "approvers": ["ag_dir"]}},
            {"id": "e", "type": "email_send", "name": "Send to Director",
             "config": {**nc.default_config("email_send"), "to": "mary@acme.test",
                        "subject": "Daily report", "body": "Approved.",
                        "attachments": []}}],
            "edges": [{"from": "a", "port": 0, "to": "e"}]}

    def test_a_click_writes_approved_and_sends_the_next_email(self):
        from app.services.approval_links import answer_click, link
        from app.services.auto_runner import AutoRunner
        from app.services.runs import RunStore

        self.workspace.write_json("workflows/click.flow", self.flow())
        store = ApprovalStore(self.workspace)
        record = store.create(flow_id="wf_click", flow_name="Click flow", run_id="r1",
                              node_id="a", config={"approvers": ["ag_dir"]},
                              owner_lookup=owner)
        address = link(self.workspace, "http://127.0.0.1:8765", record["id"],
                       "approve", "mary@acme.test")
        self.assertIn("/approve?", address)
        parts = urllib.parse.urlsplit(address)
        code, data = answer_click(self.workspace, parts.path,
                                  urllib.parse.parse_qs(parts.query))
        self.assertEqual(code, 200)
        self.assertTrue(data["saved"])
        rows = fetch_rows(ApprovalStore(self.workspace).table)
        self.assertEqual(rows[0]["status"], "approved")
        self.assertEqual(rows[0]["decided_by"], "mary@acme.test")

        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        runner = AutoRunner(self.workspace, mail=mail, runs=RunStore(self.workspace),
                            mail_send=lambda cfg, to, subject, body, files:
                            sent.append((to, subject)))
        runner.resume_decided({"notes": []})
        self.assertEqual(sent, [("mary@acme.test", "Daily report")])

    def test_a_made_up_link_changes_nothing(self):
        from app.services.approval_links import answer_click

        self.workspace.write_json("workflows/click.flow", self.flow())
        store = ApprovalStore(self.workspace)
        record = store.create(flow_id="wf_click", flow_name="Click flow", run_id="r1",
                              node_id="a", config={"approvers": ["ag_dir"]},
                              owner_lookup=owner)
        code, data = answer_click(self.workspace, "/approve",
                                  {"id": [record["id"]], "t": ["not-the-token"]})
        self.assertEqual(code, 403)
        self.assertFalse(data["saved"])
        self.assertEqual(fetch_rows(store.table)[0]["status"], "pending")

    def test_the_email_buttons_open_a_web_page(self):
        from app.services.executor import _approval_html

        html = _approval_html("Body", "ap_1", "bot@acme.test", [
            ("Approve", "http://127.0.0.1:8765/approve?id=ap_1"),
            ("Reject", "http://127.0.0.1:8765/reject?id=ap_1")])
        self.assertIn("http://127.0.0.1:8765/approve", html)
        self.assertNotIn("mailto:", html)


class StoreBridge(unittest.TestCase):
    """An approval request reaches the table, and a decision in the table comes back."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.cfg = sqlite_config(self.tmp.name)
        self.store = ApprovalStore(self.workspace, table=self.cfg)

    def make(self):
        return self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": ["ag_dir"], "mode": "Any one approver"}, owner_lookup=owner)

    def test_a_request_is_written_and_a_table_decision_is_applied(self):
        record = self.make()
        rows = fetch_rows(self.cfg)
        self.assertEqual([row["id"] for row in rows], [record["id"]])
        self.assertIn("Mary", rows[0]["approvers"])

        decided = dict(record, status="approved", decided_by="the director in the database",
                       comment="Yes")
        push(self.cfg, decided)                     # a person clicked Approve in the database
        changed = self.store.pull_decisions()
        self.assertEqual([r["id"] for r in changed], [record["id"]])
        self.assertEqual(self.store.store.get(record["id"])["status"], "approved")
        self.assertEqual(self.store.store.get(record["id"])["decided_by"],
                         "the director in the database")

    def test_a_decided_request_is_not_applied_twice(self):
        record = self.make()
        self.store.decide(record["id"], "", True, comment="Done", any_pending=True)
        push(self.cfg, dict(record, status="approved"))
        self.assertEqual(self.store.pull_decisions(), [])

    def test_the_table_error_is_reported_not_raised(self):
        broken = ApprovalTableConfig(engine="PostgreSQL", host="", database="", user="")
        store = ApprovalStore(self.workspace, table=broken)
        record = store.create(flow_id="wf1", flow_name="Office", run_id="r", node_id="n",
                              config={"approvers": ["ag_dir"]}, owner_lookup=owner)
        self.assertEqual(record["status"], "pending")
        self.assertTrue(store.table_error)


class RunnerMail(unittest.TestCase):
    """The background service emails each decision back once, and only once."""

    def test_the_runner_emails_a_decision_once(self):
        from app.services.auto_runner import AutoRunner
        from app.services.runs import RunStore

        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            cfg = sqlite_config(tmp)
            store = ApprovalStore(workspace, table=cfg)
            record = store.create(flow_id="wf1", flow_name="Office", run_id="r1",
                                  node_id="n1", config={"approvers": ["ag_dir"]},
                                  owner_lookup=owner)
            store.decide(record["id"], "", True, comment="Yes", any_pending=True)
            sent = []
            runner = AutoRunner(
                workspace, mail=ChannelConfig(smtp_host="smtp.test",
                                               smtp_user="agents@acme.test"),
                approvals=store, runs=RunStore(workspace),
                mail_send=lambda c, a, s, b, files: sent.append((a, s)))
            result = {"notes": []}
            runner.notify_decisions(result)
            runner.notify_decisions(result)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0][0], "agents@acme.test")
            self.assertIn("APPROVED", sent[0][1])
            self.assertIn("agents@acme.test", " ".join(result["notes"]))


class DecisionMail(unittest.TestCase):
    def test_the_decision_goes_to_the_agent_mailbox(self):
        record = {"id": "ap_9", "title": "Buy paper", "status": "approved",
                  "flow": "Office", "decided_by": "mary@acme.test",
                  "decided_at": "2026-12-11T09:00:00+00:00"}
        subject, body, code = decision_email(record)
        self.assertIn("ap_9", subject)
        self.assertIn("APPROVED", subject)
        self.assertIn("Office", body)
        self.assertEqual(code, "ap_9")

        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="agents@acme.test",
                             mail_from="Officemind")
        note = send_decision_email(mail, record,
                                   send=lambda cfg, a, s, b: sent.append((a, s)))
        self.assertEqual(sent[0][0], "agents@acme.test")
        self.assertIn("agents@acme.test", note)

    def test_no_mailbox_gives_a_clear_note(self):
        note = send_decision_email(None, {"id": "ap_1", "status": "approved"})
        self.assertIn("No mailbox", note)


if __name__ == "__main__":
    unittest.main()
