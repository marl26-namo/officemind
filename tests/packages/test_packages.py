import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from PySide6.QtCore import QSettings

from app.services.packages import (
    BackupManager, PackageError, PackageManager, SUPPORTED_FORMATS,
)
from app.services.plugins import PluginRegistry


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.manager = PackageManager()

    def test_create_inspect_and_extract_versioned_archive(self):
        package = self.root / "sample.ofmproject"
        self.manager.create(
            package, ".ofmproject",
            {"project.json": b'{"name":"Sample"}', "assets/brief.txt": b"brief"},
            author="Test author", description="A test project",
        )

        manifest = self.manager.validate(package)
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["package_type"], ".ofmproject")
        self.assertEqual(len(manifest["files"]), 2)

        destination = self.root / "extracted"
        self.manager.extract(package, destination)
        self.assertEqual((destination / "assets" / "brief.txt").read_bytes(), b"brief")

    def test_all_official_file_extensions_use_versioned_manifests(self):
        for extension in SUPPORTED_FORMATS:
            with self.subTest(extension=extension):
                package = self.root / f"sample{extension}"
                manifest = self.manager.create(
                    package, extension, {"payload.txt": b"data"})
                info = self.manager.validate(manifest)
                self.assertEqual(info["package_type"], extension)
                self.assertIn("compatibility", info)
                self.assertIn("dependencies", info)
                self.assertIn("security", info)

    def test_incompatible_application_version_is_rejected(self):
        package = self.root / "future.ofmdata"
        PackageManager(app_version="2.0").create(
            package, ".ofmdata", {"payload.txt": b"data"})
        with self.assertRaisesRegex(PackageError, "requires OfficeMind 2.0"):
            self.manager.validate(package)

    def test_validation_rejects_checksum_mismatch(self):
        package = self.root / "corrupt.ofmdata"
        self.manager.create(package, ".ofmdata", {"data.json": b"original"})
        manifest = self.manager.validate(package)
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("data.json", b"modified")

        with self.assertRaisesRegex(PackageError, "Integrity check failed"):
            self.manager.validate(package)

    def test_plugin_registry_installs_official_plugin_packages(self):
        package = self.root / "echo.ofmplugin"
        plugin_manifest = {
            "id": "sample.echo", "name": "Echo", "version": "1.0",
            "runtime": "python", "entrypoint": "main.py",
            "permissions": [], "target_apps": [],
        }
        source = b"print('{}')"
        self.manager.create(
            package, ".ofmplugin",
            {"plugin.json": json.dumps(plugin_manifest).encode(), "main.py": source},
            metadata={"plugin_id": "sample.echo"},
        )
        registry = PluginRegistry(self.root / "installed")
        installed = registry.install_archive(package)
        self.assertEqual(installed.manifest.plugin_id, "sample.echo")
        self.assertTrue((installed.path / "main.py").is_file())
        self.assertFalse(installed.enabled)

    def test_backup_restores_settings_plugins_and_projects(self):
        settings = QSettings(
            str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("theme", "dark")
        settings.setValue("provider/api_key", "must-not-be-exported")
        settings.setValue("provider/GROQ_KEY", "another-secret")
        settings.sync()
        app_data = self.root / "data"
        plugin_dir = app_data / "plugins" / "sample.echo"
        plugin_dir.mkdir(parents=True)
        (plugin_dir / "main.py").write_text("print('before')", encoding="utf-8")
        (app_data / "plugins" / "state.json").write_text(
            '{"sample.echo":{"enabled":false,"granted_permissions":[]}}', encoding="utf-8")
        project_dir = app_data / "projects"
        project_dir.mkdir()
        (project_dir / "demo.ofmproject").write_bytes(b"project")
        backup_path = self.root / "portable.ofmbackup"
        backups = BackupManager(app_data, settings)
        backups.create_backup(
            backup_path, {"settings", "plugins", "projects"})

        backups.inspect_backup(backup_path)
        with zipfile.ZipFile(backup_path) as archive:
            preferences = archive.read("settings/preferences.json").decode("utf-8")
        self.assertNotIn("api_key", preferences)
        self.assertNotIn("must-not-be-exported", preferences)
        self.assertNotIn("another-secret", preferences)
        (plugin_dir / "main.py").write_text("print('changed')", encoding="utf-8")
        (project_dir / "demo.ofmproject").unlink()
        settings.setValue("theme", "light")

        result = backups.restore_backup(backup_path)
        self.assertEqual(set(result["restored_components"]), {"settings", "plugins", "projects"})
        self.assertEqual((plugin_dir / "main.py").read_text(encoding="utf-8"), "print('before')")
        self.assertEqual((project_dir / "demo.ofmproject").read_bytes(), b"project")
        self.assertEqual(settings.value("theme"), "dark")
        self.assertIsNone(settings.value("provider/api_key"))

    def test_settings_package_exports_and_restores_preferences_without_credentials(self):
        source_settings = QSettings(
            str(self.root / "source-settings.ini"), QSettings.Format.IniFormat)
        source_settings.setValue("theme", "light")
        source_settings.setValue("providers/config/GROQ_MODEL", "custom-model")
        source_settings.setValue("provider/api_key", "must-not-be-exported")
        source_settings.setValue("provider/GEMINI_KEY", "another-secret")
        source_settings.sync()
        source = BackupManager(self.root / "source-data", source_settings)
        package = self.root / "portable.ofmsettings"
        source.create_settings_package(package)
        with zipfile.ZipFile(package) as archive:
            exported = archive.read("settings/preferences.json").decode("utf-8")
        self.assertNotIn("must-not-be-exported", exported)
        self.assertNotIn("provider/api_key", exported)
        self.assertNotIn("another-secret", exported)

        destination_settings = QSettings(
            str(self.root / "destination-settings.ini"), QSettings.Format.IniFormat)
        destination_settings.setValue("theme", "dark")
        destination = BackupManager(self.root / "destination-data", destination_settings)
        destination.import_settings_package(package)
        self.assertEqual(destination_settings.value("theme"), "light")
        self.assertEqual(
            destination_settings.value("providers/config/GROQ_MODEL"), "custom-model")

    def test_selective_plugin_backup_preserves_unselected_plugins(self):
        app_data = self.root / "selective-data"
        plugin_root = app_data / "plugins"
        first = plugin_root / "sample.one"
        second = plugin_root / "sample.two"
        first.mkdir(parents=True)
        second.mkdir(parents=True)
        (first / "main.py").write_text("one-before", encoding="utf-8")
        (second / "main.py").write_text("two-before", encoding="utf-8")
        state = {
            "sample.one": {"enabled": False, "granted_permissions": []},
            "sample.two": {"enabled": True, "granted_permissions": ["network"]},
        }
        (plugin_root / "state.json").write_text(json.dumps(state), encoding="utf-8")
        settings = QSettings(
            str(self.root / "selective-settings.ini"), QSettings.Format.IniFormat)
        backups = BackupManager(app_data, settings)
        path = self.root / "selective.ofmbackup"
        backups.create_backup(path, {"plugins"}, plugin_ids={"sample.one"})
        (first / "main.py").write_text("one-after", encoding="utf-8")
        (second / "main.py").write_text("two-after", encoding="utf-8")

        backups.restore_backup(
            path, components={"plugins"}, plugin_ids={"sample.one"})
        self.assertEqual((first / "main.py").read_text(encoding="utf-8"), "one-before")
        self.assertEqual((second / "main.py").read_text(encoding="utf-8"), "two-after")
        restored_state = json.loads((plugin_root / "state.json").read_text(encoding="utf-8"))
        self.assertFalse(restored_state["sample.one"]["enabled"])
        self.assertTrue(restored_state["sample.two"]["enabled"])

    def test_password_backup_requires_correct_password(self):
        app_data = self.root / "password-data"
        settings = QSettings(
            str(self.root / "password-settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("theme", "dark")
        backups = BackupManager(app_data, settings)
        path = self.root / "protected.ofmbackup"
        backups.create_backup(path, {"settings"}, password="test-passphrase")
        self.assertTrue(backups.inspect_backup(path)["encrypted"])

        with self.assertRaisesRegex(PackageError, "password is incorrect"):
            backups.restore_backup(path, password="wrong-password")
        backups.restore_backup(path, password="test-passphrase")

    def test_pinned_ed25519_signature_is_verified_and_tampering_is_rejected(self):
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest("cryptography is not installed")
        private_key = Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        public_bytes = private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        path = self.root / "signed.ofmdata"
        self.manager.create(
            path, ".ofmdata", {"data.json": b"{}"},
            signing_key=private_bytes, signer_id="office-test",
        )

        self.assertEqual(self.manager.validate(path)["signature_status"], "untrusted")
        trusted = PackageManager(trusted_signers={"office-test": public_bytes})
        manifest = trusted.validate(path)
        self.assertEqual(manifest["signature_status"], "verified")

        with zipfile.ZipFile(path, "r") as source:
            entries = {name: source.read(name) for name in source.namelist()}
        tampered_manifest = json.loads(entries["manifest.json"])
        tampered_manifest["author"] = "Changed author"
        entries["manifest.json"] = json.dumps(tampered_manifest).encode()
        with zipfile.ZipFile(path, "w") as archive:
            for name, content in entries.items():
                archive.writestr(name, content)
        with self.assertRaisesRegex(PackageError, "digital signature is invalid"):
            trusted.validate(path)


if __name__ == "__main__":
    unittest.main()
