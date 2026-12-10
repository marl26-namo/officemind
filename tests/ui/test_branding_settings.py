import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.services.branding import Branding, load_workspace, settings_path
from app.services.workspace import Workspace
from app.ui.pages.settings import SettingsPage
from app.ui.theme import DEFAULT, theme

PASSWORD = "correct horse battery"


class BrandingSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.workspace = Workspace.create(self.root, "Northstar", PASSWORD)
        self.page = SettingsPage(self.workspace)
        self.page.nav_buttons["branding"].click()
        self.branding_page = self.page.branding_page
        self.addCleanup(self.page.close)

    def tearDown(self):
        theme.set_branding(None)

    def test_branding_page_has_a_colour_editor_for_every_token(self):
        self.assertEqual(len(self.branding_page.fields), 23)
        self.assertIn("bg", self.branding_page.fields)
        self.assertIn("text", self.branding_page.fields)

    def test_a_new_colour_applies_at_once_and_is_saved(self):
        field = self.branding_page.fields["bg"]
        field.edit.setText("#101020")
        field._typed()
        self.assertEqual(theme.t["bg"], "#101020")
        saved = Branding.load(settings_path(self.workspace))
        self.assertEqual(saved.colors["bg"], "#101020")

    def test_bad_hex_is_ignored(self):
        field = self.branding_page.fields["accent"]
        before = field.value
        field.edit.setText("purple")
        field._typed()
        self.assertEqual(field.value, before)
        self.assertEqual(field.edit.text(), before)

    def test_one_company_colour_fills_every_colour_and_saves(self):
        page = self.branding_page
        page.company_field.edit.setText("#1f6feb")
        page.company_field._typed()
        colours = {field.value for field in page.fields.values()}
        self.assertTrue(all(len(value) == 7 for value in colours))
        self.assertEqual(page.fields["accent"].value, "#1f6feb")
        self.assertEqual(page.fields["bg"].value, page.fields["bg"].edit.text())
        saved = Branding.load(settings_path(self.workspace))
        self.assertEqual(saved.brand_color, "#1f6feb")
        self.assertEqual(len(saved.clean_colors()), 23)

    def test_organisation_name_is_saved(self):
        page = self.branding_page
        page.name_edit.setText("Acme Group")
        page._name_changed()
        self.assertEqual(theme.branding.organisation, "Acme Group")
        self.assertEqual(load_workspace(self.workspace).organisation, "Acme Group")

    def test_reset_returns_the_default_look(self):
        page = self.branding_page
        page.fields["bg"].edit.setText("#101020")
        page.fields["bg"]._typed()
        page.name_edit.setText("Acme")
        page._name_changed()
        page._reset()
        self.assertEqual(theme.t["bg"], DEFAULT["bg"])
        self.assertTrue(load_workspace(self.workspace).is_default)


if __name__ == "__main__":
    unittest.main()
