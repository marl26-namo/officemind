"""Who may answer, when, and only once: the approval rules that matter most."""
import json
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.services.approval_links import AnswerServer, answer_click, check_link, link
from app.services.approvals import APPROVED, ApprovalStore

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
        return []


def lookup(agent_id):
    return PEOPLE.get(agent_id, {})


def query_of(url: str) -> tuple[str, dict]:
    parts = urllib.parse.urlsplit(url)
    return parts.path, urllib.parse.parse_qs(parts.query)


class AnswerLinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.store = ApprovalStore(self.workspace)
        self.record = self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": ["ag_a"], "mode": "Any one approver"},
            owner_lookup=lookup)

    def test_opening_the_link_does_not_decide(self):
        address = link(self.workspace, "http://127.0.0.1:8765", self.record["id"],
                       "approve", "alice@acme.test")
        path, query = query_of(address)
        found = check_link(self.workspace, path, query)
        self.assertTrue(found["ok"])
        self.assertFalse(found["saved"])
        self.assertEqual(self.store.store.get(self.record["id"])["status"], "pending")

    def test_the_button_press_decides(self):
        address = link(self.workspace, "http://127.0.0.1:8765", self.record["id"],
                       "approve", "alice@acme.test")
        path, query = query_of(address)
        code, data = answer_click(self.workspace, path, query)
        self.assertEqual(code, 200)
        self.assertTrue(data["saved"])
        self.assertEqual(self.store.store.get(self.record["id"])["status"], APPROVED)

    def test_a_made_up_link_does_nothing(self):
        found = check_link(self.workspace, "/approve",
                           {"id": [self.record["id"]], "t": ["bad"], "e": ["alice@acme.test"]})
        self.assertFalse(found["ok"])
        self.assertEqual(found["code"], 403)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class AnswerServerTests(unittest.TestCase):
    """The real page: a GET shows the request, a POST records the answer."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.store = ApprovalStore(self.workspace)
        self.record = self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": ["ag_a"]}, owner_lookup=lookup)
        self.server = AnswerServer(self.workspace, f"http://127.0.0.1:{free_port()}")
        self.assertTrue(self.server.start(), self.server.error)
        self.addCleanup(self.server.stop)

    def test_a_scanner_get_changes_nothing_and_a_post_decides(self):
        address = link(self.workspace, self.server.base_url, self.record["id"],
                       "approve", "alice@acme.test")
        with urllib.request.urlopen(address, timeout=10) as page:   # noqa: S310
            text = page.read().decode("utf-8")
        self.assertIn("Confirm your answer", text)
        self.assertEqual(self.store.store.get(self.record["id"])["status"], "pending")

        post = urllib.request.Request(
            address, data=b"confirm=yes", method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(post, timeout=10) as page:      # noqa: S310
            text = page.read().decode("utf-8")
        self.assertIn("Thank you", text)
        self.assertEqual(self.store.store.get(self.record["id"])["status"], APPROVED)

    def test_a_post_without_the_button_changes_nothing(self):
        address = link(self.workspace, self.server.base_url, self.record["id"],
                       "reject", "alice@acme.test")
        post = urllib.request.Request(
            address, data=b"other=1", method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(post, timeout=10)               # noqa: S310
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()
        self.assertEqual(self.store.store.get(self.record["id"])["status"], "pending")


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.store = ApprovalStore(self.workspace)

    def make(self, mode="All approvers", people=("ag_a", "ag_b"), owner_lookup=lookup):
        return self.store.create(
            flow_id="wf1", flow_name="Office", run_id="run1", node_id="n1",
            config={"approvers": list(people), "mode": mode}, owner_lookup=owner_lookup)

    def test_a_blank_employee_id_does_not_pick_the_first_step(self):
        # The staff list was not linked, so both steps have an empty employee id.
        record = self.make(owner_lookup=lambda agent_id: {**PEOPLE[agent_id], "id": ""})
        steps = self.store.store.get(record["id"])["steps"]
        self.assertEqual([s["employee_id"] for s in steps], ["", ""])

        saved = self.store.decide(record["id"], "", True,
                                  employee_email="bob@acme.test")
        steps = saved["steps"]
        self.assertEqual(steps[1]["status"], APPROVED)
        self.assertEqual(steps[0]["status"], "pending")
        self.assertEqual(saved["status"], "pending")

    def test_an_unknown_address_is_refused(self):
        record = self.make()
        with self.assertRaises(ValueError):
            self.store.decide(record["id"], "", True, employee_email="carol@acme.test")
        self.assertEqual(self.store.store.get(record["id"])["status"], "pending")

    def test_in_order_waits_for_the_person_before(self):
        record = self.make(mode="In order (one after another)")
        with self.assertRaises(ValueError):
            self.store.decide(record["id"], "", True, employee_email="bob@acme.test")
        first = self.store.decide(record["id"], "", True, employee_email="alice@acme.test")
        self.assertEqual(first["status"], "pending")
        last = self.store.decide(record["id"], "", True, employee_email="bob@acme.test")
        self.assertEqual(last["status"], APPROVED)

    def test_one_person_cannot_answer_twice(self):
        record = self.make(mode="Any one approver")
        self.store.decide(record["id"], "", True, employee_email="alice@acme.test")
        with self.assertRaises(ValueError):
            self.store.decide(record["id"], "", False, employee_email="alice@acme.test")
        self.assertEqual(self.store.store.get(record["id"])["status"], APPROVED)

    def test_two_answers_at_the_same_moment_keep_one_answer(self):
        record = self.make()
        answers = []

        def answer(address):
            try:
                self.store.decide(record["id"], "", True, employee_email=address)
                answers.append(address)
            except ValueError:
                pass

        threads = [threading.Thread(target=answer, args=(a,))
                   for a in ("alice@acme.test", "bob@acme.test")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        saved = self.store.store.get(record["id"])
        decided = [s for s in saved["steps"] if s["status"] == APPROVED]
        self.assertEqual(len(decided), 2)
        self.assertEqual(saved["status"], APPROVED)
        self.assertEqual(len(answers), 2)


if __name__ == "__main__":
    unittest.main()
