import json
import tempfile
import unittest
from pathlib import Path

from app.services import flows
from app.services.workspace import (
    FOLDERS, HEADER_FILE, NotAWorkspace, Workspace, WorkspaceError, WorkspaceExists,
    WrongPassword, safe_name,
)

PASSWORD = "correct horse battery"


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make(self, name="FDH"):
        return Workspace.create(self.root, name, PASSWORD, kind="organization",
                                profile={"country": "Malawi"})

    def test_create_builds_the_folder_structure(self):
        ws = self.make()
        self.assertEqual(ws.path, self.root / "FDH")
        for folder in FOLDERS:
            self.assertTrue((ws.path / folder).is_dir(), folder)
        self.assertTrue((ws.path / HEADER_FILE).is_file())
        self.assertTrue(Workspace.exists(self.root, "FDH"))

    def test_header_never_holds_the_password_or_data_key(self):
        ws = self.make()
        text = (ws.path / HEADER_FILE).read_text(encoding="utf-8")
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn(ws.data_key.hex(), text)

    def test_open_with_right_and_wrong_password(self):
        self.make()
        ws = Workspace.open(self.root / "FDH", PASSWORD)
        self.assertEqual(ws.name, "FDH")
        with self.assertRaises(WrongPassword):
            Workspace.open(self.root / "FDH", "not the password")

    def test_existing_workspace_is_not_overwritten(self):
        self.make()
        with self.assertRaises(WorkspaceExists):
            self.make()

    def test_short_password_is_rejected(self):
        with self.assertRaises(WorkspaceError):
            Workspace.create(self.root, "X", "short")

    def test_not_a_workspace(self):
        (self.root / "random").mkdir()
        with self.assertRaises(NotAWorkspace):
            Workspace.open(self.root / "random", PASSWORD)

    def test_unsafe_names_are_cleaned(self):
        self.assertEqual(safe_name('A/B:C*"D" '), "A B C D")
        self.assertEqual(safe_name("con"), "con_")
        self.assertEqual(Workspace.folder_for(self.root, "../evil").parent, self.root)

    def test_flow_is_saved_encrypted_with_the_extension(self):
        ws = self.make()
        flow = flows.new_flow("Purchase", organisation_id=ws.id, agent_id="ag-procure",
                              employee_id="emp-tendai")
        ws.save_flow("purchase", flow)
        path = ws.workflows_dir / "purchase.flow"
        self.assertTrue(path.is_file())
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("ag-procure", raw)       # ids are not readable on disk
        self.assertNotIn("Purchase", raw)
        envelope = json.loads(raw)                # but the file is still JSON
        self.assertEqual(envelope["cipher"], "aes-256-gcm")
        self.assertEqual(ws.load_flow("purchase")["links"]["agent_id"], "ag-procure")
        self.assertEqual(ws.flow_stems(), ["purchase"])

    def test_flow_survives_reopening_with_the_password(self):
        ws = self.make()
        ws.save_flow("approval", flows.new_flow("Approval"))
        again = Workspace.open(ws.path, PASSWORD)
        self.assertEqual(again.load_flow("approval")["name"], "Approval")

    def test_tampered_or_swapped_flow_is_rejected(self):
        ws = self.make()
        ws.save_flow("a", flows.new_flow("A"))
        ws.save_flow("b", flows.new_flow("B"))
        (ws.workflows_dir / "a.flow").write_bytes((ws.workflows_dir / "b.flow").read_bytes())
        with self.assertRaises(WorkspaceError):
            ws.load_flow("a")

    def test_rename_and_unique_stem(self):
        ws = self.make()
        ws.save_flow("request", flows.new_flow("Request"))
        self.assertEqual(ws.unique_flow_stem("Request"), "request-2")
        ws.rename_flow("request", "purchase")
        self.assertEqual(ws.flow_stems(), ["purchase"])
        self.assertEqual(ws.load_flow("purchase")["name"], "Request")

    def test_change_password(self):
        ws = self.make()
        ws.save_flow("x", flows.new_flow("X"))
        with self.assertRaises(WrongPassword):
            ws.change_password("wrong password", "another long one")
        ws.change_password(PASSWORD, "another long one")
        with self.assertRaises(WrongPassword):
            Workspace.open(ws.path, PASSWORD)
        reopened = Workspace.open(ws.path, "another long one")
        self.assertEqual(reopened.load_flow("x")["name"], "X")

    def test_discover_lists_only_workspaces(self):
        from app.services.workspace import discover_workspaces
        self.make("Zeta Ltd")
        self.make("Acme")
        (self.root / "notes").mkdir()
        self.assertEqual([n for n, _ in discover_workspaces(self.root)], ["Acme", "Zeta Ltd"])
        self.assertEqual(discover_workspaces(self.root / "missing"), [])

    def test_path_escape_is_blocked(self):
        ws = self.make()
        with self.assertRaises(WorkspaceError):
            ws.write_json("../outside.json", {})


class FlowDocumentTests(unittest.TestCase):
    def sample(self):
        flow = flows.new_flow("Leave")
        nodes = [{"id": "n1", "type": "manual", "x": 0, "y": 0},
                 {"id": "n2", "type": "ai_agent", "x": 200, "y": 0}]
        edges = [{"id": "e1", "from": "n1", "port": 0, "to": "n2"}]
        flow["nodes"] = flows.with_connections(nodes, edges)
        flow["edges"] = edges
        return flow

    def test_connections_summarise_what_is_linked(self):
        flow = flows.validate(self.sample())
        first, second = flow["nodes"]
        self.assertEqual(first["connections"]["out"], [{"port": 0, "to": "n2"}])
        self.assertEqual(second["connections"]["in"], [{"port": 0, "from": "n1"}])

    def test_dangling_connection_is_rejected(self):
        flow = self.sample()
        flow["edges"].append({"id": "e2", "from": "n1", "port": 0, "to": "ghost"})
        with self.assertRaises(flows.FlowError):
            flows.validate(flow)

    def test_duplicate_node_ids_are_rejected(self):
        flow = self.sample()
        flow["nodes"].append({"id": "n1", "type": "if"})
        with self.assertRaises(flows.FlowError):
            flows.validate(flow)

    def test_newer_version_is_refused(self):
        flow = self.sample()
        flow["version"] = 99
        with self.assertRaises(flows.FlowError):
            flows.validate(flow)


if __name__ == "__main__":
    unittest.main()
