import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.pages.builder import BuilderPage


class BuilderTabsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_workflow_page_only_shows_workflows_and_editor_tabs(self):
        page = BuilderPage()
        self.addCleanup(page.close)

        self.assertEqual(list(page.tabs.buttons), ["Workflows", "Editor"])
        self.assertEqual(page.stack.count(), 2)

        page.show_tab("Editor")
        self.assertEqual(page.stack.currentIndex(), 1)
        page.show_tab("Workflows")
        self.assertEqual(page.stack.currentIndex(), 0)


if __name__ == "__main__":
    unittest.main()
