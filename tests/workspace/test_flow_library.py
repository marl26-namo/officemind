import tempfile
import unittest
from pathlib import Path

from app.services.flow_library import FlowLibrary
from app.services.workspace import Workspace


class FlowLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Workspace.create(self.tmp.name, "FDH", "password123")
        self.lib = FlowLibrary(self.ws)

    def test_file_name_follows_the_workflow_name(self):
        stem, flow = self.lib.create("Purchase request", agent_id="ag-1", employee_id="emp-1")
        self.assertEqual(stem, "purchase-request")
        self.assertTrue((self.ws.path / "workflows" / "purchase-request.flow").is_file())
        self.assertEqual(flow["links"]["organisation_id"], self.ws.id)

    def test_same_name_gets_a_new_file(self):
        a, _ = self.lib.create("Request")
        b, _ = self.lib.create("Request")
        self.assertEqual((a, b), ("request", "request-2"))

    def test_name_check_ignores_case_and_own_file(self):
        stem, _ = self.lib.create("Approval")
        self.assertTrue(self.lib.name_taken("approval"))
        self.assertFalse(self.lib.name_taken("approval", except_stem=stem))

    def test_unreadable_file_is_listed_as_failed(self):
        self.lib.create("Good")
        (self.ws.workflows_dir / "bad.flow").write_text("not json")
        rows = {r["stem"]: r for r in self.lib.summaries()}
        self.assertEqual(rows["good"]["status"], "draft")
        self.assertEqual(rows["bad"]["status"], "failed")
        self.assertTrue(rows["bad"]["error"])

    def test_rename_changes_name_and_file(self):
        stem, _ = self.lib.create("Request")
        new = self.lib.rename(stem, "Purchase")
        self.assertEqual(new, "purchase")
        self.assertEqual(self.ws.flow_stems(), ["purchase"])
        self.assertEqual(self.lib.load("purchase")["name"], "Purchase")

    def test_save_updates_modified_and_keeps_ids(self):
        stem, flow = self.lib.create("Leave", agent_id="ag-hr", employee_id="emp-hr")
        flow["status"] = "active"
        self.lib.save(stem, flow)
        loaded = self.lib.load(stem)
        self.assertEqual(loaded["status"], "active")
        self.assertEqual(loaded["links"]["agent_id"], "ag-hr")
        self.assertEqual(loaded["links"]["employee_id"], "emp-hr")


if __name__ == "__main__":
    unittest.main()
