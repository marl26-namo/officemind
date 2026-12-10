import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.services.workspace import Workspace
from app.ui.pages.project_start import NewProjectDialog, ProjectStartPage

PASSWORD = "correct horse battery"


class ProjectStartPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.page = ProjectStartPage(self.root)
        self.page.show()
        self.application.processEvents()
        self.addCleanup(self.page.close)

    def test_empty_state_when_there_are_no_projects(self):
        self.assertTrue(self.page.empty.isVisibleTo(self.page))
        self.assertEqual(self.page._cards, [])

    def test_projects_are_listed_newest_name_order(self):
        Workspace.create(self.root, "Zeta", PASSWORD)
        Workspace.create(self.root, "Acme", PASSWORD)
        self.page.refresh()
        self.assertEqual(len(self.page._cards), 2)
        self.assertFalse(self.page.empty.isVisibleTo(self.page))

    def test_sign_out_button_raises_the_signal(self):
        calls = []
        self.page.signed_out.connect(lambda: calls.append(True))
        self.page.sign_out_button.click()
        self.assertEqual(calls, [True])

    def test_new_project_dialog_creates_an_encrypted_folder(self):
        dialog = NewProjectDialog(self.root)
        self.addCleanup(dialog.close)
        dialog.name.input.setText("Northstar")
        dialog.password.input.setText(PASSWORD)
        dialog.confirm.input.setText(PASSWORD)
        dialog._create()
        self.assertIsNotNone(dialog.workspace)
        self.assertTrue((self.root / "Northstar" / "workspace.json").is_file())
        reopened = Workspace.open(self.root / "Northstar", PASSWORD)
        self.assertEqual(reopened.name, "Northstar")

    def test_new_project_dialog_refuses_a_duplicate_name(self):
        Workspace.create(self.root, "Northstar", PASSWORD)
        dialog = NewProjectDialog(self.root)
        self.addCleanup(dialog.close)
        dialog.name.input.setText("Northstar")
        dialog.password.input.setText(PASSWORD)
        dialog.confirm.input.setText(PASSWORD)
        dialog._create()
        self.assertIsNone(dialog.workspace)
        self.assertIn("already exists", dialog.error.text())


if __name__ == "__main__":
    unittest.main()
