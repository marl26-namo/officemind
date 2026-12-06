import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.services.plugins import PluginError, PluginRegistry


class PluginRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "plugins"
        self.root.mkdir()
        self.registry = PluginRegistry(self.root)

    def _package(self, entrypoint="main.py", permission="documents.read"):
        package = Path(self.temporary.name) / "example.zip"
        manifest = {
            "id": "sample.echo",
            "name": "Echo",
            "version": "1.0.0",
            "runtime": "python",
            "entrypoint": entrypoint,
            "permissions": [permission] if permission else [],
            "target_apps": ["word"],
        }
        source = (
            "import json, sys\n"
            "request = json.loads(sys.stdin.readline())\n"
            "print(json.dumps({'action': request['action'], 'payload': request['payload'], "
            "'permissions': request['permissions']}))\n"
        )
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("plugin.json", json.dumps(manifest))
            archive.writestr(entrypoint, source)
        return package

    def test_install_enable_invoke_and_disable(self):
        self.registry.install_archive(self._package())
        with self.assertRaisesRegex(PluginError, "disabled"):
            self.registry.invoke("sample.echo", "inspect", {})

        self.registry.set_enabled("sample.echo", True, {"documents.read"})
        response = self.registry.invoke("sample.echo", "inspect", {"file": "report.docx"})
        self.assertEqual(response["action"], "inspect")
        self.assertEqual(response["payload"], {"file": "report.docx"})
        self.assertEqual(response["permissions"], ["documents.read"])

        with self.assertRaisesRegex(PluginError, "not been granted"):
            self.registry.invoke("sample.echo", "inspect", {}, {"documents.write"})
        self.registry.set_enabled("sample.echo", False)
        self.assertFalse(self.registry.get_plugin("sample.echo").granted_permissions)

    def test_enable_rejects_undeclared_permissions(self):
        self.registry.install_archive(self._package(permission=""))
        with self.assertRaisesRegex(PluginError, "did not declare"):
            self.registry.set_enabled("sample.echo", True, {"network"})

    def test_update_disables_and_revokes_prior_grants(self):
        self.registry.install_archive(self._package())
        self.registry.set_enabled("sample.echo", True, {"documents.read"})
        self.registry.install_archive(self._package())
        plugin = self.registry.get_plugin("sample.echo")
        self.assertFalse(plugin.enabled)
        self.assertEqual(plugin.granted_permissions, ())

    def test_frozen_app_requires_an_external_python_runtime(self):
        self.registry.install_archive(self._package())
        self.registry.set_enabled("sample.echo", True, {"documents.read"})
        with patch("app.services.plugins.sys.frozen", True, create=True), patch.dict(
                os.environ, {"OFFICEMIND_PYTHON": ""}), patch(
                "app.services.plugins.shutil.which", return_value=None):
            with self.assertRaisesRegex(PluginError, "Python plugins.*require Python"):
                self.registry.invoke("sample.echo", "inspect", {})

    def test_archive_path_traversal_is_rejected(self):
        package = Path(self.temporary.name) / "unsafe.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("../outside.txt", "unsafe")
        with self.assertRaisesRegex(PluginError, "path outside its root"):
            self.registry.install_archive(package)
        self.assertFalse((Path(self.temporary.name) / "outside.txt").exists())

    def test_entrypoint_path_traversal_is_rejected(self):
        with self.assertRaisesRegex(PluginError, "path outside its root"):
            self.registry.install_archive(self._package("../outside.py"))

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for hybrid plugin test")
    def test_hybrid_plugin_passes_python_result_to_javascript(self):
        package = Path(self.temporary.name) / "hybrid.zip"
        manifest = {
            "id": "sample.hybrid",
            "name": "Hybrid",
            "version": "1.0.0",
            "runtime": "hybrid",
            "entrypoint": {"python": "prepare.py", "javascript": "finish.js"},
            "permissions": [],
        }
        python_source = (
            "import json, sys\n"
            "request = json.loads(sys.stdin.readline())\n"
            "print(json.dumps({'prepared': request['payload']}))\n"
        )
        javascript_source = (
            "let input = '';\n"
            "process.stdin.on('data', chunk => input += chunk);\n"
            "process.stdin.on('end', () => {\n"
            "  const request = JSON.parse(input);\n"
            "  process.stdout.write(JSON.stringify({received: request.payload}) + '\\n');\n"
            "});\n"
        )
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("plugin.json", json.dumps(manifest))
            archive.writestr("prepare.py", python_source)
            archive.writestr("finish.js", javascript_source)

        self.registry.install_archive(package)
        self.registry.set_enabled("sample.hybrid", True)
        result = self.registry.invoke("sample.hybrid", "transform", {"value": 7})
        self.assertEqual(result, {"received": {"prepared": {"value": 7}}})


if __name__ == "__main__":
    unittest.main()
