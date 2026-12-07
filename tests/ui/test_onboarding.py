import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from app.ui.auth.validation import is_valid_email, password_score
from app.ui.onboarding import OnboardingWindow


class OnboardingTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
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
        QTest.qWait(500)
        return self.window.setup


class AuthTests(OnboardingTestCase):
    def test_opens_on_login(self):
        self.assertEqual(self.window.current_page, "login")

    def test_auth_screen_fits_compact_window(self):
        self.window.resize(680, 520)
        self.application.processEvents()

        self.assertEqual(self.window.size().width(), 680)
        self.assertEqual(self.window.size().height(), 520)
        self.assertTrue(self.window.login.frame.art_holder.isHidden())

    def test_login_validates_before_opening_setup(self):
        login = self.window.login
        login.email.setText("not-an-email")
        login.password.setText("demo")
        login._submit()
        self.assertEqual(login.message.text(), "Enter a valid email address.")
        self.assertEqual(login.email_field.frame.property("state"), "invalid")
        self.assertEqual(self.window.current_page, "login")

        login.email.setText("alex@example.com")
        self.assertEqual(login.email_field.frame.property("state"), "normal")
        login.password.setText("")
        login._submit()
        self.assertEqual(login.message.text(), "Enter your password to continue.")

        login.password.setText("demo")
        login.submit_button.click()
        self.assertTrue(login.submit_button.is_loading)
        self.assertEqual(self.window.current_page, "login")
        QTest.qWait(500)
        self.assertEqual(self.window.current_page, "setup")
        self.assertEqual(self.window.setup.user_email, "alex@example.com")

    def test_password_can_be_shown_and_hidden(self):
        field = self.window.login.password_field
        edit = self.window.login.password
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Password)
        field.reveal.click()
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Normal)
        field.reveal.click()
        self.assertEqual(edit.echoMode(), type(edit).EchoMode.Password)

    def test_forgot_password_shows_preview_notice(self):
        self.window.login.forgot_button.click()
        self.assertIn("preview", self.window.login.message.text())

    def test_registration_validates_and_opens_setup(self):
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
        QTest.qWait(500)
        self.assertEqual(self.window.current_page, "setup")
        self.assertEqual(self.window.setup.user_name, "Alex Morgan")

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


class SetupWizardTests(OnboardingTestCase):
    def test_personal_workspace_flow_completes(self):
        wizard = self.sign_in()
        self.assertEqual(wizard.current_step_key, "workspace")
        self.assertEqual(wizard.percent.text(), "0% complete")
        self.assertFalse(wizard.tabs_bar.isVisibleTo(wizard))  # single-section step: no tabs

        wizard.next()
        self.assertEqual(wizard.current_step_key, "details")
        self.assertEqual(wizard.steps[1].name.text(), "Alex's workspace")
        self.assertEqual(wizard.current_step.section_names(), ["General", "Region"])
        self.assertTrue(wizard.tabs_bar.isVisibleTo(wizard))

        wizard.next()
        self.assertEqual(wizard.current_section, "Region")
        wizard.next()
        self.assertEqual(wizard.current_step_key, "apps")
        wizard.steps[2].tiles["tnm_mpamba"].click()
        wizard.steps[2].tiles["slack"].click()
        wizard.next()
        self.assertEqual(wizard.current_step_key, "ai")
        wizard.steps[3].cards["Google Gemini"].click()
        wizard.next()
        self.assertEqual(wizard.current_step_key, "review")
        self.assertEqual(wizard.next_button.text(), "Launch workspace")
        self.assertEqual(wizard.progress.value(), 83)  # 5 of 6 pages done

        wizard.next()
        result = self.completed[0]
        self.assertEqual(result["kind"], "personal")
        self.assertEqual(result["name"], "Alex's workspace")
        self.assertEqual(result["apps"], ["tnm_mpamba", "slack"])
        self.assertEqual(result["ai_provider"], "gemini")
        self.assertEqual(result["user_email"], "alex@example.com")
        self.assertEqual(result["invites"], [])

    def test_organisation_flow_has_team_tab_and_validates(self):
        self.window.login.register_button.click()
        page = self.window.registration
        page.full_name.setText("Alex Morgan")
        page.email.setText("alex@example.com")
        page.password.setText("correct horse")
        page.confirm_password.setText("correct horse")
        page.submit_button.click()
        QTest.qWait(500)
        wizard = self.window.setup

        wizard.steps[0].organization_button.click()
        wizard.next()
        details = wizard.steps[1]
        self.assertEqual(wizard.current_step_key, "details")
        self.assertEqual(wizard.current_step.section_names(), ["General", "Team", "Region"])
        self.assertEqual(details.name.text(), "")

        wizard.next()
        self.assertEqual(wizard.message.text(), "Enter an organisation name.")
        self.assertEqual(wizard.current_section, "General")

        details.name.input.setText("Northstar Studio")
        wizard.next()
        self.assertEqual(wizard.current_section, "Team")
        details.invites.setText("not-an-email")
        wizard.next()
        self.assertIn("Check this email address", wizard.message.text())
        self.assertEqual(wizard.current_section, "Team")

        details.invites.setText("teammate@example.com, other@example.com")
        wizard.next()
        wizard.next()  # Region -> Apps
        wizard.next()  # Apps -> AI
        wizard.next()  # AI -> Review
        wizard.next()  # launch
        result = self.completed[0]
        self.assertEqual(result["kind"], "organization")
        self.assertEqual(result["name"], "Northstar Studio")
        self.assertEqual(result["user_name"], "Alex Morgan")
        self.assertEqual(result["invites"], ["teammate@example.com", "other@example.com"])
        self.assertEqual(result["ai_provider"], "groq")

    def test_previous_and_stepper_navigation(self):
        wizard = self.sign_in()
        wizard.next()
        wizard.next()
        wizard.next()
        self.assertEqual(wizard.current_step_key, "apps")

        wizard.previous()
        self.assertEqual(wizard.current_step_key, "details")
        self.assertEqual(wizard.current_section, "Region")
        wizard.go_to_step(0)
        self.assertEqual(wizard.current_step_key, "workspace")
        wizard.go_to_step(3)  # cannot skip ahead
        self.assertEqual(wizard.current_step_key, "workspace")

        wizard.previous()
        self.assertEqual(self.window.current_page, "login")

    def test_tabs_only_reach_visited_sections(self):
        wizard = self.sign_in()
        wizard.next()
        wizard.go_to_section(1)
        self.assertEqual(wizard.current_section, "General")
        wizard.next()
        wizard.go_to_section(0)
        self.assertEqual(wizard.current_section, "General")

    def test_review_summarises_answers(self):
        wizard = self.sign_in()
        for _ in range(5):
            wizard.next()
        self.assertEqual(wizard.current_step_key, "review")
        texts = [w.text() for w in wizard.steps[4].summary.findChildren(type(wizard.title))]
        self.assertIn("Personal", texts)
        self.assertIn("Alex's workspace", texts)


if __name__ == "__main__":
    unittest.main()
