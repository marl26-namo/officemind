import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.services.workspace import Workspace
from app.ui.auth.validation import is_valid_email, password_score
from app.ui.onboarding import OnboardingWindow
from app.ui.workspace_dialogs import set_workspace_root

PASSWORD = "correct horse battery"


class OnboardingTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        set_workspace_root(self.root)
        self.settings = QSettings("OfficeMind", "OfficeMindAI")
        for key in ("session_email", "session_name"):
            self.settings.remove(key)
        self.window = OnboardingWindow()
        self.window.show()
        self.application.processEvents()
        self.addCleanup(self.window.close)
        self.completed = []
        self.window.completed.connect(self.completed.append)

    def sign_in(self, email="alex@example.com"):
        self.window.login.email.setText(email)
        self.window.login.password.setText("demo")
        self.window.login.submit_button.click()
        QTest.qWait(600)
        return self.window.projects

    def register(self, name="Alex Morgan", email="alex@example.com"):
        self.window.login.register_button.click()
        page = self.window.registration
        page.full_name.setText(name)
        page.email.setText(email)
        page.password.setText(PASSWORD)
        page.confirm_password.setText(PASSWORD)
        page.submit_button.click()
        QTest.qWait(700)
        return page


class AuthTests(OnboardingTestCase):
    def test_opens_on_login(self):
        self.assertEqual(self.window.current_page, "login")

    def test_auth_screen_fits_compact_window(self):
        self.window.resize(680, 520)
        self.application.processEvents()

        self.assertEqual(self.window.size().width(), 680)
        self.assertEqual(self.window.size().height(), 520)
        self.assertTrue(self.window.login.frame.art_holder.isHidden())

    def test_login_validates_then_opens_the_project_list(self):
        login = self.window.login
        login.email.setText("not-an-email")
        login.password.setText("demo")
        login._submit()
        self.assertEqual(login.message.text(), "Enter a valid email address.")
        self.assertEqual(login.email_field.frame.property("state"), "invalid")
        self.assertEqual(self.window.current_page, "login")

        login.email.setText("alex@example.com")
        login.password.setFocus()       # leave the field, so its focus styling clears
        self.application.processEvents()
        self.assertEqual(login.email_field.frame.property("state"), "normal")
        login.password.setText("")
        login._submit()
        self.assertEqual(login.message.text(), "Enter your password to continue.")

        login.password.setText("demo")
        login.submit_button.click()
        self.assertTrue(login.submit_button.is_loading)
        self.assertEqual(self.window.current_page, "login")
        QTest.qWait(600)
        self.assertEqual(self.window.current_page, "projects")
        self.assertEqual(self.window.projects.user_label.text(), "Alex")
        self.assertEqual(self.settings.value("session_email"), "alex@example.com")

    def test_password_can_be_shown_and_hidden(self):
        field = self.window.login.password_field
        edit = self.window.login.password
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Password)
        field.reveal.click()
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Normal)
        field.reveal.click()
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Password)

    def test_forgot_password_shows_a_notice(self):
        self.window.login.forgot_button.click()
        self.assertIn("preview", self.window.login.message.text())

    def test_registration_validates_and_opens_the_project_list(self):
        self.window.login.register_button.click()
        self.assertEqual(self.window.current_page, "registration")
        self.assertIsNotNone(self.window.registration.graphicsEffect())
        page = self.window.registration
        page.full_name.setText("Alex Morgan")
        page.email.setText("alex@example.com")
        page.password.setText("correct horse")
        page.confirm_password.setText("different password")
        page._submit()
        self.assertIn("do not match", page.message.text())
        self.assertEqual(self.window.current_page, "registration")

        page.confirm_password.setText("correct horse")
        page.submit_button.click()
        self.assertTrue(page.submit_button.is_loading)
        self.assertEqual(self.window.current_page, "registration")
        QTest.qWait(700)
        self.assertEqual(self.window.current_page, "projects")
        self.assertEqual(self.window.projects.user_label.text(), "Alex Morgan")

    def test_registration_requires_name_email_and_long_password(self):
        page = self.window.registration
        page._submit()
        self.assertEqual(page.message.text(), "Enter your name.")
        page.full_name.setText("Alex")
        page._submit()
        self.assertEqual(page.message.text(), "Enter a valid email address.")
        page.email.setText("alex@example.com")
        page.password.setText("short")
        page._submit()
        self.assertIn("at least 8", page.message.text())

    def test_password_strength_meter_follows_input(self):
        page = self.window.registration
        page.password.setText("Abcdefgh1234!")
        self.assertEqual(page.strength._word.text(), "Strong")
        page.password.setText("")
        self.assertEqual(page.strength._word.text(), "")

    def test_validation_helpers(self):
        self.assertTrue(is_valid_email(" a@b.co "))
        self.assertFalse(is_valid_email("a@b"))
        self.assertEqual(password_score(""), 0)
        self.assertGreater(password_score("Abcdefgh1234!"), password_score("abcdefgh"))


class ProjectStartFlowTests(OnboardingTestCase):
    def test_a_saved_session_skips_the_login_screen(self):
        self.settings.setValue("session_email", "maya@example.com")
        self.settings.setValue("session_name", "Maya Phiri")
        again = OnboardingWindow()
        self.addCleanup(again.close)
        again.show()
        self.assertEqual(again.current_page, "projects")
        self.assertEqual(again.projects.user_label.text(), "Maya Phiri")

    def test_sign_out_returns_to_login_and_forgets_the_session(self):
        self.sign_in()
        self.window.projects.sign_out_button.click()
        self.assertEqual(self.window.current_page, "login")
        self.assertFalse(str(self.settings.value("session_email", "") or ""))

    def test_project_list_shows_the_projects_on_this_computer(self):
        self.sign_in()
        self.assertTrue(self.window.projects.empty.isVisibleTo(self.window.projects))
        Workspace.create(self.root, "Northstar Studio", PASSWORD)
        self.window.projects.refresh()
        self.assertEqual(len(self.window.projects._cards), 1)
        self.assertFalse(self.window.projects.empty.isVisibleTo(self.window.projects))


if __name__ == "__main__":
    unittest.main()
