import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.ui.pages.mcp import McpPage
from mcp_servers.common import gate


class McpPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        settings = QSettings(str(self.home / "s.ini"), QSettings.Format.IniFormat)
        settings.setValue("mcp/autoPrompt", False)
        self.page = McpPage(self.home, settings)
        self.addCleanup(self.page.timer.stop)

    def test_heartbeat_marks_app_online(self):
        self.assertTrue(gate.app_online(self.home))

    def test_pending_request_listed_and_decided(self):
        pending = self.home / "approvals" / "pending"
        pending.mkdir(parents=True)
        rid = "a" * 32
        import json, time
        (pending / f"{rid}.json").write_text(json.dumps({
            "id": rid, "server": "word", "app": "Microsoft Word", "tool": "add_table",
            "category": "write", "args": {}, "created": time.time(), "expires": time.time() + 60}))
        self.page._tick()
        self.assertEqual(self.page._pending_ids, (rid,))
        self.page.decide(rid, "approve")
        self.assertTrue((self.home / "approvals" / "decisions" / f"{rid}.json").is_file())

    def test_policy_changes_are_saved(self):
        row = self.page.permissions_tab._rows["word"]
        row["combos"]["write"].setCurrentIndex(gate.MODES.index("deny"))
        policy = gate.server_policy(gate.load_policy(self.home), "word")
        self.assertEqual(policy["default"]["write"], "deny")


if __name__ == "__main__":
    unittest.main()
