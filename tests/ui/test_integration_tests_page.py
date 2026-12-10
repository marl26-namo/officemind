import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.services.integrations import INTEGRATION_TYPES
from app.ui.integration_hub import get_hub
from app.ui.pages.integration_tests import IntegrationTestPage


class FakeTransport:
    def __init__(self):
        self.calls = []

    def __call__(self, call):
        self.calls.append(call)
        return {"status": 200, "body": {"status": "success", "amount": "1000"}}


class TestPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.hub = get_hub()
        self.record = self.hub.add_custom(
            "PayChangu wallet", "Mobile money", "Test wallet",
            {"environment": "Sandbox", "url": "https://api.paychangu.com",
             "merchant_id": "12345", "api_key": "sk_test"})
        self.addCleanup(self.hub.remove_custom, self.record["id"])

    def page(self):
        page = IntegrationTestPage()
        page.transport = FakeTransport()
        page.reload_targets()
        return page

    def test_the_saved_integration_is_listed_with_its_tests(self):
        page = self.page()
        self.assertEqual(page.target.currentData(), self.record["id"])
        labels = [page.action.itemText(i) for i in range(page.action.count())]
        self.assertIn("Collect a payment", labels)
        self.assertIn("amount", page.inputs)

    def test_a_payment_test_shows_each_step_and_the_answer(self):
        page = self.page()
        page.inputs["amount"].setText("1250")
        page.inputs["phone"].setText("0991234567")
        result = page.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(page.transport.calls[0]["body"]["amount"], 1250)
        page.show_result(result)
        self.assertEqual(page.summary.text(), "Passed")
        self.assertIn("amount", page.answer.toPlainText())
        self.assertGreaterEqual(page.steps_col.count(), 3)

    def test_a_failed_test_is_marked_on_the_page(self):
        page = self.page()
        page.inputs["phone"].setText("")          # a required input is empty
        result = page.execute()
        self.assertFalse(result["ok"])
        page.show_result(result)
        self.assertEqual(page.summary.text(), "Failed")

    def test_an_empty_list_asks_for_an_integration(self):
        page = IntegrationTestPage()
        page.target.clear()
        page.target.addItem("No saved integrations yet", None)
        page._target_changed()
        self.assertFalse(page.run_button.isEnabled())
        self.assertFalse(page.execute()["ok"])

    def test_a_google_sheet_shows_the_sign_in_button_and_its_tests(self):
        record = self.hub.add_custom(
            "Budget sheet", "Google Sheets", "Read the budget",
            {"url": "https://docs.google.com/spreadsheets/d/abc-123_XY/edit",
             "client_id": "123-abc.apps.googleusercontent.com"})
        self.addCleanup(self.hub.remove_custom, record["id"])
        page = self.page()
        page.target.setCurrentIndex(page.target.findData(record["id"]))
        self.assertFalse(page.signin_button.isHidden())
        labels = [page.action.itemText(i) for i in range(page.action.count())]
        self.assertIn("Read a range", labels)
        self.assertIn("Add a row", labels)

    def test_types_have_actions_for_the_page(self):
        self.assertIn("Mobile money", INTEGRATION_TYPES)


if __name__ == "__main__":
    unittest.main()
