import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.pages.marketplace import AddIntegrationDialog


class AddIntegrationDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def make_dialog(self):
        dialog = AddIntegrationDialog()
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_api_fields_remain_alive_after_switching_categories(self):
        dialog = self.make_dialog()
        for index in (1, 2, 3, 0, 4, 3):
            dialog.kind.setCurrentIndex(index)

        dialog.name.setCurrentText("Custom HTTP API")
        dialog.endpoint.setText("https://api.example.test/v1")
        dialog._save()

        self.assertEqual(dialog.result_data["category"], "APIs")
        self.assertEqual(dialog.result_data["endpoint"], "https://api.example.test/v1")

    def test_database_fields_remain_alive_after_switching_categories(self):
        dialog = self.make_dialog()
        dialog.kind.setCurrentIndex(2)
        dialog.db_url.setText("postgresql://localhost/example")
        dialog.kind.setCurrentIndex(3)
        dialog.kind.setCurrentIndex(2)
        dialog._save()

        self.assertEqual(dialog.result_data["category"], "Databases")
        self.assertEqual(dialog.result_data["database_url"], "postgresql://localhost/example")


if __name__ == "__main__":
    unittest.main()
