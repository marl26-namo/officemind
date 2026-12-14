"""Connect → Tools: a switch per tool, saved in the project, and no new window."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.services.ai_tools import KEYS
from app.services.workspace import Workspace
from app.ui.pages.tools_page import ToolsPage


class ToolsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ws = Workspace.create(tempfile.mkdtemp(), "Acme", "correct horse battery 9!")
        self.page = ToolsPage(self.ws)
        self.addCleanup(self.page.deleteLater)

    def test_every_tool_has_a_switch_that_starts_off(self):
        self.assertEqual(list(self.page.rows), list(KEYS))
        self.assertTrue(all(not row.switch.isChecked() for row in self.page.rows.values()))
        self.assertIn("All tools are off", self.page.folder_note.text())

    def test_a_switch_is_saved_and_read_back(self):
        self.page.rows["pdf"].switch.setChecked(True)
        self.application.processEvents()
        self.assertTrue(self.page.toolbox.is_on("pdf"))
        self.assertEqual(self.page.rows["pdf"].state.text(), "On")
        self.assertIn("PDF documents", self.page.folder_note.text())
        # A new page on the same project reads the switch from the project.
        self.assertTrue(ToolsPage(self.ws).toolbox.is_on("pdf"))

    def test_the_chat_uses_the_tools_that_are_on(self):
        from unittest.mock import patch

        from app.ui.pages.assistant import AIReplyWorker, AssistantPage, ToolReplyWorker
        page = AssistantPage(self.ws)
        self.addCleanup(page.deleteLater)
        self.assertIn("Turn tools on", page.tools_note.text())
        page.provider.clear()
        page.provider.addItem("Fake AI", "p1")
        page._toolbox.set_on("word", True)
        page._refresh_tools_note()
        self.assertIn("Word documents", page.tools_note.text())
        with patch.object(ToolReplyWorker, "start"):
            page._start_chat("Make a report")
        self.assertIsInstance(page._tool_worker, ToolReplyWorker)
        self.assertIn('"word"', page._tool_chat.system())
        self.assertIsNone(page._worker)

    def test_with_no_tools_the_chat_is_plain(self):
        from unittest.mock import patch

        from app.ui.pages.assistant import AIReplyWorker, AssistantPage
        page = AssistantPage(self.ws)
        self.addCleanup(page.deleteLater)
        page.provider.clear()
        page.provider.addItem("Fake AI", "p1")
        with patch.object(AIReplyWorker, "start"):
            page._start_chat("Hello")
        self.assertIsInstance(page._worker, AIReplyWorker)
        self.assertIsNone(page._tool_worker)

    def test_the_tab_is_under_connect(self):
        from app.ui.main_window import MainWindow
        window = MainWindow(self.ws)
        window.show()
        self.addCleanup(window.close)
        self.assertIn("tools", window.nav_buttons)
        window.go("tools")
        self.application.processEvents()
        self.assertIs(window.stack.currentWidget(), window.pages["tools"])
        self.assertEqual(window.crumb.text(), "Tools")


if __name__ == "__main__":
    unittest.main()
