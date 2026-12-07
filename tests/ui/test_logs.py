import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from app.data.integrations import CATALOG
from app.data.sample import APPROVALS, DOCUMENTS, EXECUTIONS, STEP_NAMES
from app.ui.pages.logs import ElidedLabel, LogsPage


class LogsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_execution_statuses_are_plain_tone_labeled_text(self):
        page = LogsPage()
        self.addCleanup(page.close)
        page.show()
        self.application.processEvents()

        statuses = page.table.findChildren(QLabel)
        text = {widget.text(): widget for widget in statuses}
        self.assertIn("Success", text)
        self.assertEqual(text["Success"].property("executionStatus"), "ok")
        self.assertIsNone(text["Success"].property("badge"))
        self.assertEqual(text["Failed"].property("executionStatus"), "err")
        self.assertIsNone(text["Failed"].property("badge"))

    def test_sample_integration_keys_exist_in_catalog(self):
        keys = (
            [execution[2] for execution in EXECUTIONS]
            + [key for key, _ in STEP_NAMES]
            + [approval[5] for approval in APPROVALS]
            + [document[2] for document in DOCUMENTS]
        )
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(key, CATALOG)

    def test_elided_label_uses_three_dots_and_keeps_full_tooltip(self):
        text = "A deliberately long workflow name"
        widget = ElidedLabel(text, "h3")
        widget.setFixedWidth(70)
        widget.show()
        self.application.processEvents()

        self.assertTrue(widget.text().endswith("..."))
        self.assertEqual(widget.toolTip(), text)

        widget.setFixedWidth(400)
        self.application.processEvents()
        self.assertEqual(widget.text(), text)


if __name__ == "__main__":
    unittest.main()
