"""Theme text scaling and breakpoint-driven restyling (needs PySide6)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.theme import stylesheet, theme


class ThemeScalingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(setattr, theme, "text_pref", theme.text_pref)
        self.addCleanup(setattr, theme, "window_scale", theme.window_scale)
        theme.text_pref, theme.window_scale = 1.0, 1.0

    def test_larger_text_size_produces_larger_stylesheet_fonts(self):
        normal = stylesheet(theme.t)
        theme.set_text_size(1.3)
        self.assertIn("font-size: 17px", stylesheet(theme.t))
        self.assertNotEqual(normal, stylesheet(theme.t))

    def test_changed_signal_fires_only_on_breakpoint_change(self):
        seen = []
        theme.changed.connect(seen.append)
        self.addCleanup(theme.changed.disconnect, seen.append)
        theme.set_window_width(1000)
        theme.set_window_width(1100)      # same breakpoint: no restyle
        self.assertEqual(seen, [])
        theme.set_window_width(700)       # compact
        self.assertEqual(len(seen), 1)
        theme.set_window_width(650)       # still compact
        self.assertEqual(len(seen), 1)

    def test_px_follows_scale(self):
        base = theme.px(40)
        theme.set_text_size(1.3)
        self.assertGreater(theme.px(40), base)


if __name__ == "__main__":
    unittest.main()
