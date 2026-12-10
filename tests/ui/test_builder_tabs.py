import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.services.flow_library import FlowLibrary
from app.services.workspace import Workspace
from app.ui.pages.builder import BuilderPage


class BuilderTabsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.workspace = Workspace.create(self.folder.name, "FDH", "password123")
        self.library = FlowLibrary(self.workspace)

    def make_page(self):
        page = BuilderPage(self.workspace)
        self.addCleanup(page.close)
        return page

    def test_workflow_page_only_shows_workflows_and_editor_tabs(self):
        self.library.create("Approval", agent_id="ag-hr", employee_id="emp-mphatso")
        page = self.make_page()

        self.assertEqual(list(page.tabs.buttons), ["Workflows", "Editor"])
        self.assertEqual(page.stack.count(), 2)

        page.show_tab("Editor")
        self.assertEqual(page.stack.currentIndex(), 1)
        page.show_tab("Workflows")
        self.assertEqual(page.stack.currentIndex(), 0)

    def test_empty_workspace_stays_on_the_list(self):
        page = self.make_page()
        page.show_tab("Editor")
        self.assertEqual(page.stack.currentIndex(), 0)
        self.assertFalse(page.list_view.empty.isHidden())

    def test_list_shows_flow_files(self):
        self.library.create("Purchase", agent_id="ag-procure", employee_id="emp-tendai")
        self.library.create("Request")
        page = self.make_page()
        self.assertEqual(sorted(page.list_view._ids), ["purchase", "request"])

    def test_new_workflow_is_stored_with_nodes_and_ids(self):
        stem, _ = self.library.create("Purchase", agent_id="ag-procure",
                                      employee_id="emp-tendai",
                                      agent={"name": "Procurement Agent"})
        page = self.make_page()
        page.open_workflow(stem)
        page._write(quiet=True)

        saved = self.library.load(stem)
        self.assertEqual(len(saved["nodes"]), 2)            # trigger + agent
        self.assertEqual(len(saved["edges"]), 1)
        self.assertEqual(saved["links"]["agent_id"], "ag-procure")
        self.assertEqual(saved["links"]["employee_id"], "emp-tendai")
        first, second = sorted(saved["nodes"], key=lambda n: n["x"])
        self.assertEqual(first["connections"]["out"][0]["to"], second["id"])
        self.assertEqual(second["connections"]["in"][0]["from"], first["id"])

    def test_graph_survives_closing_and_reopening(self):
        stem, _ = self.library.create("Leave", agent_id="ag-hr", employee_id="emp-mphatso")
        page = self.make_page()
        page.open_workflow(stem)
        node_ids = sorted(n.node_id for n in page.scene.nodes())
        page._write(quiet=True)

        again = self.make_page()
        again.open_workflow(stem)
        self.assertEqual(sorted(n.node_id for n in again.scene.nodes()), node_ids)
        self.assertEqual(len(again.scene.edges()), 1)

    def test_steps_of_a_missing_integration_are_kept_in_the_file(self):
        stem, flow = self.library.create("Legacy")
        flow["nodes"] = [
            {"id": "n_a", "type": "manual", "x": 0, "y": 0, "trigger": True},
            {"id": "n_b", "type": "removed_integration", "x": 200, "y": 0},
        ]
        flow["edges"] = [{"id": "e_1", "from": "n_a", "port": 0, "to": "n_b"}]
        self.library.save(stem, flow)
        page = self.make_page()
        page.open_workflow(stem)
        self.assertEqual(len(page.scene.nodes()), 1)
        page._write(quiet=True)
        saved = self.library.load(stem)
        self.assertEqual({n["id"] for n in saved["nodes"]}, {"n_a", "n_b"})
        self.assertEqual(len(saved["edges"]), 1)


if __name__ == "__main__":
    unittest.main()
