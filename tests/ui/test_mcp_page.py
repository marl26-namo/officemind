import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QBoxLayout, QPushButton, QWidget

from app.ui.pages.mcp import McpPage
from app.ui.responsive import FlowLayout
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

    def test_no_tab_forces_the_page_wider_than_a_narrow_window(self):
        # QStackedWidget takes the widest tab's minimum, so one wide tab used to
        # clip every tab (the Save button and the card edges were cut off).
        self.page.resize(640, 700)
        self.page.show()
        self.application.processEvents()
        inner = self.page.findChildren(QWidget, options=Qt.FindChildOption.FindChildrenRecursively)
        scroll = next(w for w in inner if w.metaObject().className() == "QScrollArea")
        self.assertLessEqual(scroll.widget().minimumSizeHint().width(), scroll.viewport().width())

    def test_config_tab_stacks_when_narrow_and_sits_side_by_side_when_wide(self):
        tab = self.page.config_tab
        self.page.show()
        self.page.resize(1200, 800)       # the tab is laid out by the page, so resize the page
        self.application.processEvents()
        self.assertEqual(tab.root.direction(), QBoxLayout.Direction.LeftToRight)
        self.page.resize(700, 900)
        self.application.processEvents()
        self.assertEqual(tab.root.direction(), QBoxLayout.Direction.TopToBottom)


class FlowLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_wraps_to_more_rows_when_narrow_and_min_width_is_one_item(self):
        host = QWidget()
        flow = FlowLayout(host, spacing=10)
        for _ in range(4):
            button = QPushButton("x")
            button.setFixedSize(100, 30)
            flow.addWidget(button)
        self.assertEqual(flow.heightForWidth(1000), 30)          # one row
        self.assertEqual(flow.heightForWidth(230), 30 * 2 + 10)   # two per row
        self.assertEqual(flow.minimumSize().width(), 100)         # never wider than one item


if __name__ == "__main__":
    unittest.main()
