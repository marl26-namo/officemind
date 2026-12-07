"""UI smoke test for the AI Agents page (needs PySide6; the engine has its own tests in tests/agents)."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.agents.store import OrgStore
from app.ui.pages.agents import AgentsPage
from app.ui.pages.agents_dialogs import AgentSetupDialog


class AgentsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = OrgStore(f"{self.tmp.name}/agents.db")
        self.addCleanup(self.store.close)
        self.boss = self.store.save_employee(name="Boss", position="Director", email="boss@acme.test")
        self.sec = self.store.save_employee(name="Tiya", position="Secretary", email="tiya@acme.test",
                                            phone="265888111222", manager_id=self.boss)
        self.page = AgentsPage(store=self.store)
        self.addCleanup(self.page.close)

    def create_agent(self, employee_id):
        dialog = AgentSetupDialog(self.store)
        dialog.employee.setCurrentIndex(dialog.employee.findData(employee_id))
        dialog.role.setCurrentText("Secretary")
        dialog._next()
        dialog._next()
        dialog._next()
        dialog.close()
        self.page._refresh_all()

    def test_create_agent_for_selected_employee_uses_role_template(self):
        self.create_agent(self.sec)
        agent = self.store.agent_for(self.sec)
        self.assertEqual(agent["role"], "Secretary")
        self.assertIn("leave_request", [w["id"] for w in agent["workflows"]])

    def test_workflow_toggle_persists(self):
        self.create_agent(self.sec)
        agent = self.store.agent_for(self.sec)
        self.page._toggle_workflow(agent["id"], "leave_request", False)
        flows = {w["id"]: w["enabled"] for w in self.store.agent_for(self.sec)["workflows"]}
        self.assertFalse(flows["leave_request"])
        self.assertTrue(flows["forward_message"])


if __name__ == "__main__":
    unittest.main()
