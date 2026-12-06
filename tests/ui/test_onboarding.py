import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.onboarding import OnboardingWindow


class OnboardingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = OnboardingWindow()
        self.window.show()
        self.application.processEvents()
        self.addCleanup(self.window.close)

    def test_mock_login_can_open_personal_workspace(self):
        completed = []
        self.window.completed.connect(completed.append)

        self.assertEqual(self.window.current_page, "welcome")
        self.window.welcome.continue_button.click()
        self.assertEqual(self.window.current_page, "login")
        self.window.login.email.setText("not-an-email")
        self.window.login.password.setText("demo")
        self.window.login._submit()
        self.assertEqual(self.window.login.message.text(), "Enter a valid email address.")
        self.assertEqual(self.window.current_page, "login")

        self.window.login.email.setText("alex@example.com")
        self.window.login._submit()
        self.assertEqual(self.window.current_page, "workspace")
        self.window.workspace.personal_button.click()
        self.assertEqual(completed[0]["kind"], "personal")
        self.assertEqual(completed[0]["user_email"], "alex@example.com")

    def test_registration_and_organisation_setup_validate_and_complete(self):
        completed = []
        self.window.completed.connect(completed.append)
        self.window.welcome.create_button.click()
        self.window.registration.full_name.setText("Alex Morgan")
        self.window.registration.email.setText("alex@example.com")
        self.window.registration.password.setText("correct horse")
        self.window.registration.confirm_password.setText("different password")
        self.window.registration._submit()
        self.assertIn("do not match", self.window.registration.message.text())
        self.assertEqual(self.window.current_page, "registration")

        self.window.registration.confirm_password.setText("correct horse")
        self.window.registration._submit()
        self.assertEqual(self.window.current_page, "workspace")
        self.window.workspace.organization_button.click()
        self.assertEqual(self.window.current_page, "organization")

        self.window.organization.organization_name.setText("Northstar Studio")
        self.window.organization.invites.setText("not-an-email")
        self.window.organization._submit()
        self.assertIn("Check this email address", self.window.organization.message.text())
        self.assertEqual(completed, [])

        self.window.organization.invites.setText("teammate@example.com")
        self.window.organization._submit()
        self.assertEqual(completed[0]["kind"], "organization")
        self.assertEqual(completed[0]["name"], "Northstar Studio")
        self.assertEqual(completed[0]["user_name"], "Alex Morgan")
        self.assertEqual(completed[0]["invites"], ["teammate@example.com"])


if __name__ == "__main__":
    unittest.main()
