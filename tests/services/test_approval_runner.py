"""Resuming a decided workflow once, and the next approver in an in-order request."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agents.channels import ChannelConfig
from app.services.approvals import ApprovalStore
from app.services.auto_runner import AutoRunner
from app.services.runs import RunStore

PEOPLE = {
    "ag_a": {"id": "emp_a", "name": "Alice", "email": "alice@acme.test"},
    "ag_b": {"id": "emp_b", "name": "Bob", "email": "bob@acme.test"},
}


class FakeWorkspace:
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


def lookup(agent_id):
    return PEOPLE.get(agent_id, {})


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.workspace.write_json("workflows/office.flow", {
            "id": "wf1", "name": "Office", "nodes": [
                {"id": "n1", "type": "approval",
                 "config": {"answer_url": "http://127.0.0.1:8765"}}]})
        self.store = ApprovalStore(self.workspace)
        self.mail = ChannelConfig(smtp_host="smtp.test", smtp_user="agents@acme.test")
        self.sent = []

    def runner(self):
        return AutoRunner(self.workspace, mail=self.mail, approvals=self.store,
                          runs=RunStore(self.workspace),
                          mail_send=lambda cfg, to, subject, body, files:
                          self.sent.append((to, subject)))

    def make(self, mode="All approvers"):
        return self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": ["ag_a", "ag_b"], "mode": mode},
            owner_lookup=lookup)

    def test_one_request_is_claimed_once(self):
        record = self.make(mode="Any one approver")
        self.store.decide(record["id"], "", True, employee_email="alice@acme.test")
        runner = self.runner()
        first = runner._claim(record["id"])
        self.assertIsNotNone(first)
        self.assertEqual(first["resumed"], "claiming")
        self.assertIsNone(runner._claim(record["id"]))

    def test_a_failed_run_is_not_tried_again(self):
        record = self.make(mode="Any one approver")
        self.store.decide(record["id"], "", True, employee_email="alice@acme.test")
        runner = self.runner()
        runner._claim(record["id"])
        saved = runner._finish_claim(record["id"], {"status": "error", "error": "no network"})
        self.assertEqual(saved["resumed"], "failed")
        self.assertEqual(saved["resume_error"], "no network")
        self.assertIsNone(runner._claim(record["id"]))

    def test_an_expired_request_is_not_resumed(self):
        record = self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": ["ag_a"], "mode": "All approvers",
                    "timeout_hours": 1, "on_timeout": "Expire"},
            owner_lookup=lookup,
            now=datetime.now(timezone.utc) - timedelta(hours=2))
        self.assertEqual(record["status"], "pending")
        self.store.expire_due(datetime.now(timezone.utc))
        self.assertEqual(self.store.store.get(record["id"])["status"], "expired")

        result = {"notes": [], "errors": []}
        runner = self.runner()
        runner.resume_decided(result)
        saved = self.store.store.get(record["id"])
        self.assertEqual(saved["resumed"], "expired")
        self.assertIn("expired", " ".join(result["notes"]))
        self.assertIsNone(runner._claim(record["id"]))

    def test_in_order_emails_the_next_approver_once(self):
        record = self.make(mode="In order (one after another)")
        self.store.decide(record["id"], "", True, employee_email="alice@acme.test")
        runner = self.runner()
        result = {"notes": [], "errors": []}
        runner.notify_next_approver(result)
        self.assertEqual([to for to, _subject in self.sent], ["bob@acme.test"])
        runner.notify_next_approver(result)
        self.assertEqual(len(self.sent), 1)
        saved = self.store.store.get(record["id"])
        self.assertIn("bob@acme.test", saved["notified"])


if __name__ == "__main__":
    unittest.main()
