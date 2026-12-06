import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from app.ui.pages.agents import AgentsPage


class AgentWorkflowAssignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        settings = QSettings(
            str(Path(self.temporary.name) / "agents.ini"),
            QSettings.Format.IniFormat,
        )
        settings.setValue("agents/list", json.dumps([
            {
                "id": "agent-a",
                "name": "Agent A",
                "role": "Finance",
                "purpose": "Review invoices",
                "approval_required": True,
            },
            {
                "id": "agent-b",
                "name": "Agent B",
                "role": "Operations",
                "purpose": "Prepare reports",
                "approval_required": False,
            },
        ]))
        self.page = AgentsPage(settings)
        self.addCleanup(self.page.close)

    def test_workflow_assignment_is_one_to_one(self):
        self.page.agents[0]["workflow_id"] = "invoice-intake-approval"
        with patch(
                "app.ui.pages.agents.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes):
            self.page._assign_workflow("agent-b", "invoice-intake-approval")

        assignments = [agent["workflow_id"] for agent in self.page.agents]
        self.assertEqual(assignments, ["", "invoice-intake-approval"])
        self.assertEqual(assignments.count("invoice-intake-approval"), 1)


if __name__ == "__main__":
    unittest.main()
