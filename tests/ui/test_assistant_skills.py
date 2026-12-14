"""The AI Assistant shows its skills, and a skill fills the composer."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.services import skills
from app.ui.pages.assistant import AssistantPage
from app.ui.pages.approvals import ApprovalsPage


class AssistantSkillsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = AssistantPage()
        self.addCleanup(self.page.deleteLater)

    def test_the_panel_lists_every_skill_with_group_headings(self):
        keys = [self.page.skill_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.page.skill_list.count())]
        self.assertEqual(sorted(key for key in keys if key),
                         sorted(skill.key for skill in skills.SKILLS))
        headings = [self.page.skill_list.item(i).text()
                    for i in range(self.page.skill_list.count())
                    if not self.page.skill_list.item(i).data(Qt.ItemDataRole.UserRole)]
        self.assertIn("WRITE", headings)
        self.assertIn("AUTOMATE", headings)

    def test_a_click_puts_the_skill_prompt_in_the_composer(self):
        row = next(i for i in range(self.page.skill_list.count())
                   if self.page.skill_list.item(i).data(Qt.ItemDataRole.UserRole) == "report")
        self.page._skill_clicked(self.page.skill_list.item(row))
        self.assertEqual(self.page.input.text(), skills.prompt_for("report"))
        self.assertIn("Report", self.page.chat_badge.text())

    def test_a_heading_does_nothing(self):
        before = self.page.input.text()
        headings = [self.page.skill_list.item(i) for i in range(self.page.skill_list.count())
                    if not self.page.skill_list.item(i).data(Qt.ItemDataRole.UserRole)]
        self.page._skill_clicked(headings[0])
        self.assertEqual(self.page.input.text(), before)

    def test_the_search_shortens_the_list(self):
        self.page.skill_search.setText("minutes")
        keys = [self.page.skill_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.page.skill_list.count())]
        self.assertIn("meeting_minutes", keys)
        self.assertNotIn("report", keys)

    def test_no_match_says_so(self):
        self.page.skill_search.setText("zzzz")
        self.assertEqual(self.page.skill_list.count(), 1)
        self.assertIn("No skill", self.page.skill_list.item(0).text())


class ApprovalsOnlineCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_the_page_shows_the_online_database_controls(self):
        page = ApprovalsPage()
        self.addCleanup(page.deleteLater)
        self.assertFalse(page.online_card.isHidden())
        self.assertIn("127.0.0.1", page.online_note.text())
        self.assertFalse(page.service_button.isEnabled())
        self.assertFalse(page.sync_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
