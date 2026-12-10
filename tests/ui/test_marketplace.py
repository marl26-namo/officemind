import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit

from app.data.integrations import CATALOG, ONLINE_PLUGINS
from app.services.integrations import INTEGRATION_TYPES, sync_catalog
from app.ui.icons import clear_node_icon_cache, node_pixmap
from app.services.workspace import Workspace
from app.ui.integration_hub import IntegrationHub
from app.ui.pages.integration_dialog import AddIntegrationDialog


class AddIntegrationDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def make_dialog(self, **kwargs):
        dialog = AddIntegrationDialog(**kwargs)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_name_is_plain_text_and_type_is_the_dropdown(self):
        dialog = self.make_dialog()
        self.assertIsInstance(dialog.name, QLineEdit)
        self.assertNotIsInstance(dialog.name, QComboBox)
        self.assertEqual([dialog.kind.itemText(i) for i in range(dialog.kind.count())],
                         list(INTEGRATION_TYPES))

    def test_each_type_has_its_own_form(self):
        dialog = self.make_dialog()
        self.assertEqual(set(dialog.forms), set(INTEGRATION_TYPES))
        dialog.kind.setCurrentIndex(dialog.kind.findData("Database"))
        self.assertIs(dialog.stack.currentWidget(), dialog.forms["Database"])
        self.assertIn("connection", dialog.forms["Database"].inputs)
        self.assertNotIn("connection", dialog.forms["REST API"].inputs)

    def test_conditional_fields_follow_the_authentication_choice(self):
        dialog = self.make_dialog()
        dialog.kind.setCurrentIndex(dialog.kind.findData("REST API"))
        form = dialog.forms["REST API"]
        token = form._rows["token"][1]
        self.assertTrue(token.isHidden())
        form.inputs["auth"].setCurrentText("Bearer token")
        self.assertFalse(token.isHidden())
        form.inputs["auth"].setCurrentText("None")
        self.assertTrue(token.isHidden())

    def test_save_requires_name_and_type_fields(self):
        dialog = self.make_dialog()
        dialog.kind.setCurrentIndex(dialog.kind.findData("REST API"))
        dialog._save()
        self.assertIsNone(dialog.result_data)
        dialog.name.setText("Billing")
        dialog.forms["REST API"].inputs["url"].setText("https://billing.example.test/v1")
        dialog._save()
        self.assertEqual(dialog.result_data["name"], "Billing")
        self.assertEqual(dialog.result_data["type"], "REST API")
        self.assertEqual(dialog.result_data["config"]["url"], "https://billing.example.test/v1")

    def test_existing_node_icon_is_saved_with_custom_integration(self):
        dialog = self.make_dialog()
        dialog.name.setText("Billing")
        dialog.kind.setCurrentIndex(dialog.kind.findData("REST API"))
        dialog.forms["REST API"].inputs["url"].setText("https://billing.example.test/v1")
        dialog.icon_source.setCurrentIndex(dialog.icon_source.findData("existing"))
        dialog.builtin_icon.setCurrentIndex(dialog.builtin_icon.findData("google.png"))
        dialog._save()
        self.assertEqual(dialog.result_data["icon"], "google.png")

    def test_values_survive_switching_types(self):
        dialog = self.make_dialog()
        dialog.kind.setCurrentIndex(dialog.kind.findData("Database"))
        dialog.forms["Database"].inputs["connection"].setText("postgresql://localhost/example")
        dialog.kind.setCurrentIndex(dialog.kind.findData("REST API"))
        dialog.kind.setCurrentIndex(dialog.kind.findData("Database"))
        dialog.name.setText("Ledger")
        dialog._save()
        self.assertEqual(dialog.result_data["config"]["connection"], "postgresql://localhost/example")

    def test_google_sheets_has_a_sign_in_button_instead_of_a_copied_token(self):
        dialog = self.make_dialog()
        dialog.kind.setCurrentIndex(dialog.kind.findData("Google Sheets"))
        form = dialog.forms["Google Sheets"]
        self.assertIn("sign_in", form.buttons)
        self.assertEqual(form.buttons["sign_in"].text(), "Sign in with Google")
        self.assertIn("refresh_token", form.inputs)
        dialog.name.setText("Budget")
        form.inputs["url"].setText("https://docs.google.com/spreadsheets/d/abc-123_XY/edit")
        form.inputs["client_id"].setText("123-abc.apps.googleusercontent.com")
        form.inputs["token"].setText("ya29.token")
        dialog._save()
        self.assertEqual(dialog.result_data["config"]["token"], "ya29.token")
        self.assertNotIn("sign_in", dialog.result_data["config"])

    def test_editing_loads_existing_values(self):
        record = {"id": "custom_1", "name": "Hook", "type": "Webhook", "description": "d",
                  "config": {"direction": "Incoming (trigger)", "path": "/orders"}}
        dialog = self.make_dialog(existing=record)
        self.assertEqual(dialog.name.text(), "Hook")
        self.assertEqual(dialog.current_type(), "Webhook")
        self.assertEqual(dialog.forms["Webhook"].inputs["path"].text(), "/orders")


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def tearDown(self):
        sync_catalog([], set())

    def test_adding_a_custom_integration_creates_a_node(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = IntegrationHub(Workspace.create(folder, "Test", "password123"))
            changes = []
            hub.changed.connect(lambda: changes.append(1))
            self.assertEqual(ONLINE_PLUGINS, [])
            record = hub.add_custom("Billing", "REST API", "", {"url": "https://b.example.test"},
                                    "google.png")
            self.assertIn(record["id"], CATALOG)
            self.assertEqual(CATALOG[record["id"]].icon, "google.png")
            self.assertEqual(len(changes), 1)
            hub.remove_custom(record["id"])
            self.assertNotIn(record["id"], CATALOG)
            self.assertNotIn(record["id"], CATALOG)

    def test_uploaded_icons_are_saved_in_node_icon_folder(self):
        from unittest.mock import patch

        from PySide6.QtCore import QBuffer, QIODevice, Qt
        from PySide6.QtGui import QPixmap

        from app.ui.icons import store_node_icon

        with tempfile.TemporaryDirectory() as folder:
            pixmap = QPixmap(12, 12)
            pixmap.fill(Qt.GlobalColor.red)
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            pixmap.save(buffer, "PNG")
            with patch("app.ui.icons.NODE_ICONS_DIR", Path(folder)):
                filename = store_node_icon(bytes(buffer.data()), "brand-logo.jpg")
                self.assertTrue((Path(folder) / filename).is_file())
                self.assertEqual(Path(filename).suffix, ".png")
                record = {"id": "custom_test", "name": "Custom", "type": "MCP server",
                          "config": {}, "icon": filename}
                sync_catalog([record], set())
                try:
                    self.assertFalse(node_pixmap(record["id"], 32).isNull())
                finally:
                    sync_catalog([], set())
                    clear_node_icon_cache()


if __name__ == "__main__":
    unittest.main()
