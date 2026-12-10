import base64
import json
import tempfile
import unittest
from pathlib import Path

from app.services.backup import create_backup, restore_backup
from app.services.branding import (
    BRANDING_EXTENSION, Branding, BrandingError, COLOR_TOKENS, load_workspace,
    palette_from_color, save_workspace, set_logo, settings_path,
)
from app.services.workspace import Workspace

PASSWORD = "correct horse battery"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


class BrandingFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_default_is_empty(self):
        branding = Branding()
        self.assertTrue(branding.is_default)
        self.assertEqual(branding.clean_colors(), {})

    def test_round_trip_keeps_name_colours_and_logo(self):
        branding = Branding(organisation="Acme Group",
                            colors={"bg": "#101020", "accent": "#00AAFF"},
                            logo=PNG, logo_name="acme.png")
        path = branding.save(self.root / "acme")
        self.assertEqual(path.suffix, BRANDING_EXTENSION)
        loaded = Branding.load(path)
        self.assertEqual(loaded.organisation, "Acme Group")
        self.assertEqual(loaded.colors, {"bg": "#101020", "accent": "#00aaff"})
        self.assertEqual(loaded.logo, PNG)
        self.assertFalse(loaded.is_default)

    def test_file_is_readable_json(self):
        path = Branding(organisation="Acme").save(self.root / "acme.ofms")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["format"], "officemind-settings")
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["organisation"], "Acme")

    def test_unknown_and_bad_colours_are_dropped(self):
        branding = Branding(colors={"bg": "#112233", "nope": "#445566",
                                    "text": "red", "accent": "#12345"})
        self.assertEqual(branding.clean_colors(), {"bg": "#112233"})
        path = branding.save(self.root / "x.ofms")
        self.assertEqual(Branding.load(path).clean_colors(), {"bg": "#112233"})

    def test_one_company_colour_makes_the_whole_palette(self):
        colors = palette_from_color("#0a84ff")
        self.assertEqual(set(colors), set(COLOR_TOKENS))
        for value in colors.values():
            self.assertRegex(value, r"^#[0-9a-f]{6}$")
        self.assertEqual(colors["accent"], "#0a84ff")
        self.assertNotEqual(colors["bg"], colors["surface"])

    def test_a_very_dark_company_colour_stays_readable(self):
        colors = palette_from_color("#0a1f44")
        red = int(colors["accent"][1:3], 16) + int(colors["accent"][3:5], 16) \
            + int(colors["accent"][5:7], 16)
        self.assertGreater(red, 3 * 0x40)

    def test_a_bad_company_colour_is_refused(self):
        with self.assertRaises(BrandingError):
            palette_from_color("blue")

    def test_company_colour_is_saved_in_the_file(self):
        branding = Branding(organisation="Acme", brand_color="#1F6FEB",
                            colors=palette_from_color("#1f6feb"))
        path = branding.save(self.root / "acme.ofms")
        self.assertEqual(Branding.load(path).brand_color, "#1f6feb")

    def test_logo_type_is_checked(self):
        branding = Branding()
        with self.assertRaises(BrandingError):
            set_logo(branding, b"not an image")
        set_logo(branding, PNG, "logo.png")
        self.assertEqual(branding.logo, PNG)

    def test_large_logo_is_refused(self):
        with self.assertRaises(BrandingError):
            set_logo(Branding(), b"\x89PNG\r\n\x1a\n" + b"x" * (2 * 1024 * 1024))

    def test_other_files_are_refused(self):
        path = self.root / "notes.ofms"
        path.write_text('{"hello": 1}', encoding="utf-8")
        with self.assertRaises(BrandingError):
            Branding.load(path)

    def test_newer_file_is_refused(self):
        path = self.root / "new.ofms"
        path.write_text(json.dumps({"format": "officemind-settings", "version": 99}),
                        encoding="utf-8")
        with self.assertRaises(BrandingError):
            Branding.load(path)

    def test_project_file_lives_in_the_settings_folder(self):
        workspace = Workspace.create(self.root, "Northstar", PASSWORD)
        self.assertEqual(settings_path(workspace),
                         workspace.path / "settings" / "branding.ofms")
        self.assertTrue(load_workspace(workspace).is_default)
        save_workspace(workspace, Branding(organisation="Northstar Bank"))
        self.assertEqual(load_workspace(workspace).organisation, "Northstar Bank")

    def test_a_project_backup_keeps_the_settings_file(self):
        workspace = Workspace.create(self.root, "Northstar", PASSWORD)
        save_workspace(workspace, Branding(organisation="Northstar Bank"))
        backup = create_backup(workspace, self.root / "northstar.omb")
        restored = restore_backup(backup, PASSWORD, self.root / "restored")
        self.assertEqual(load_workspace(restored).organisation, "Northstar Bank")

    def test_a_damaged_project_file_is_ignored(self):
        workspace = Workspace.create(self.root, "Northstar", PASSWORD)
        settings_path(workspace).write_text("not json", encoding="utf-8")
        self.assertTrue(load_workspace(workspace).is_default)


if __name__ == "__main__":
    unittest.main()
