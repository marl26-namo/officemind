import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QBoxLayout, QLabel

from app.data.integrations import CATALOG, ONLINE_PLUGINS
from app.ui.main_window import MainWindow
from app.ui.icons import (
    APP_ICON_PATH, BRAND_DIR, NODE_ICONS_DIR, NODE_ICON_FILES, node_pixmap,
)
from app.ui.widgets import IconButton


class SidebarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()
        self.window.show()
        self.application.processEvents()
        self.addCleanup(self.window.close)

    def test_ui_assets_resolve_from_project_root(self):
        project_root = APP_ICON_PATH.parents[1]
        self.assertEqual(APP_ICON_PATH, project_root / "assets" / "officemind.svg")
        self.assertEqual(BRAND_DIR, project_root / "assets" / "brands")
        self.assertTrue(APP_ICON_PATH.is_file())
        self.assertTrue(BRAND_DIR.is_dir())

    def test_matching_node_icons_use_assets(self):
        # Brand icons stay available as optional icons for custom integrations.
        icon_keys = (set(CATALOG) | {plugin.key for plugin in ONLINE_PLUGINS}
                     | {"gmail", "gdrive", "gdocs", "gsheets", "gcalendar", "outlook",
                        "whatsapp", "slack", "telegram", "plugin_gmail", "plugin_gdrive",
                        "plugin_gsheets", "plugin_gcalendar", "plugin_outlook"})
        self.assertTrue(set(NODE_ICON_FILES).issubset(icon_keys))
        self.assertEqual(
            set(NODE_ICON_FILES.values()),
            {path.name for path in NODE_ICONS_DIR.glob("*.png")},
        )
        for key, filename in NODE_ICON_FILES.items():
            with self.subTest(key=key):
                source = QPixmap(str(NODE_ICONS_DIR / filename))
                self.assertFalse(source.isNull())
                expected = source.scaled(
                    64,
                    64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                expected.setDevicePixelRatio(2)
                self.assertEqual(node_pixmap(key, 32).toImage(), expected.toImage())

    def test_no_integrations_are_preset(self):
        self.assertEqual(ONLINE_PLUGINS, [])
        self.assertTrue(all(item.core for item in CATALOG.values() if not item.dynamic))
        marketplace = self.window.pages["marketplace"]
        self.assertEqual(marketplace.custom_cards, [])

    def test_sidebar_auto_collapses_when_window_is_narrow(self):
        self.window.resize(1100, 700)
        self.application.processEvents()
        self.assertTrue(self.window._collapsed)
        self.assertEqual(self.window.sidebar.width(), 72)

        self.window.resize(1300, 700)
        self.application.processEvents()
        self.assertFalse(self.window._collapsed)
        self.assertEqual(self.window.sidebar.width(), 240)

    def test_dropdown_items_indent_with_their_icons(self):
        group = self.window.nav_groups["WORKSPACE"]
        self.assertEqual(group.layout().contentsMargins().left(), 12)
        self.assertFalse(self.window.nav_buttons["dashboard"].icon().isNull())

        self.window._set_sidebar_collapsed(True)
        self.assertEqual(group.layout().contentsMargins().left(), 0)
        self.assertFalse(self.window.nav_buttons["dashboard"].icon().isNull())

        self.window._set_sidebar_collapsed(False)
        self.assertEqual(group.layout().contentsMargins().left(), 12)

    def test_main_screens_adapt_to_compact_window(self):
        self.window._sidebar_override = False
        self.window.resize(760, 520)
        self.application.processEvents()

        self.assertEqual(self.window.width(), 760)
        self.assertEqual(self.window.search.width(), 120)
        self.assertTrue(self.window._collapsed)
        tests_page = self.window.pages["tests"]
        self.window.go("tests")
        self.application.processEvents()
        self.assertLessEqual(tests_page.columns.count(), 2)

        assistant = self.window.pages["assistant"]
        self.window.go("assistant")
        self.application.processEvents()
        self.assertTrue(assistant.history_panel.isHidden())

        logs = self.window.pages["logs"]
        self.window.go("logs")
        self.application.processEvents()
        self.assertFalse(logs.detail_panel.isHidden())
        self.assertEqual(
            logs.body_layout.direction(),
            QBoxLayout.Direction.TopToBottom,
        )

        marketplace = self.window.pages["marketplace"]
        self.window.go("marketplace")
        self.application.processEvents()
        self.assertLessEqual(marketplace.search.width(), 300)

        self.window.resize(1000, 700)
        self.application.processEvents()
        self.assertFalse(self.window._collapsed)

    def test_collapsed_sidebar_shows_centered_icons_without_labels(self):
        self.window._set_sidebar_collapsed(True)
        self.assertTrue(self.window.logo_mark.isVisible())
        self.assertEqual(self.window.logo_mark.size().width(), 24)
        for button in self.window.nav_buttons.values():
            self.assertEqual(button.text(), "")
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.property("collapsed"))
            self.assertEqual(button.toolTip(), button.full_text)
        self.assertEqual(self.window.settings_back_button.text(), "")
        self.assertFalse(self.window.settings_back_button.icon().isNull())

        self.window._set_sidebar_collapsed(False)
        self.assertEqual(self.window.logo_mark.size().width(), 34)
        for button in self.window.nav_buttons.values():
            self.assertEqual(button.text(), button.full_text)
            self.assertFalse(button.property("collapsed"))

    def test_main_window_uses_officemind_branding(self):
        self.assertEqual(self.window.windowTitle(), "OfficeMind")
        self.assertFalse(self.window.windowIcon().isNull())

    def test_settings_is_pinned_and_profile_is_removed(self):
        self.assertNotIn("user_text", self.window.__dict__)
        self.assertEqual(self.window.nav_buttons["settings"].icon_name, "gear")
        self.assertTrue(self.window.collapse_btn.isVisible())
        sidebar_labels = [
            widget.text() for widget in self.window.sidebar.findChildren(QLabel)
        ]
        self.assertNotIn("Alex M.", sidebar_labels)

    def test_email_tab_is_replaced_by_the_test_tab(self):
        self.assertNotIn("email", self.window.nav_buttons)
        self.assertNotIn("email", self.window.pages)
        self.assertIn("tests", self.window.nav_buttons)
        self.window.go("tests")
        self.assertIs(self.window.stack.currentWidget(), self.window.pages["tests"])
        self.assertEqual(self.window.crumb.text(), "Test connections")

    def test_page_navigation_uses_fade_transition(self):
        self.window.go("builder")
        self.assertIs(self.window.stack.currentWidget(), self.window.pages["builder"])
        self.assertIsNotNone(self.window.pages["builder"].graphicsEffect())

    def test_loading_button_disables_and_restores_itself(self):
        button = IconButton("play", "Run workflow", "primary")
        button.set_loading(True)
        self.assertTrue(button.is_loading)
        self.assertFalse(button.isEnabled())
        self.assertFalse(button.icon().isNull())

        button.set_loading(False)
        self.assertFalse(button.is_loading)
        self.assertTrue(button.isEnabled())
        self.assertEqual(button.icon_name, "play")

    def test_profile_avatar_opens_logout_menu_and_logout_closes_window(self):
        QTest.mouseClick(self.window.profile_avatar, Qt.MouseButton.LeftButton)
        self.application.processEvents()
        self.assertTrue(self.window.profile_menu.isVisible())
        self.assertEqual(self.window.logout_action.text(), "Log out")

        self.window.logout_action.trigger()
        self.application.processEvents()
        self.assertFalse(self.window.isVisible())

    def test_settings_replaces_sidebar_and_back_restores_previous_page(self):
        main_navigation = self.window.main_nav_widget
        self.window.go("builder")
        self.window.go("settings")
        self.application.processEvents()

        settings = self.window.pages["settings"]
        self.assertIs(self.window.nav_scroll.widget(), settings.navigation)
        self.assertTrue(self.window.logo_mark.isVisible())
        self.assertEqual(self.window.brand_text.text(), "OfficeMind")
        self.assertTrue(self.window.settings_back_button.isVisible())
        self.assertFalse(self.window.settings_nav_button.isVisible())
        settings.nav_buttons["backup"].click()
        self.application.processEvents()
        self.assertIs(settings.stack.currentWidget(), settings.backup_page)

        self.window.settings_back_button.click()
        self.application.processEvents()
        self.assertIs(self.window.nav_scroll.widget(), main_navigation)
        self.assertIs(self.window.stack.currentWidget(), self.window.pages["builder"])


if __name__ == "__main__":
    unittest.main()
