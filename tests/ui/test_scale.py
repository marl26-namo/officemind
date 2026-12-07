"""Rules for text scaling and breakpoints (no Qt needed)."""
import unittest

from app.ui.scale import (
    MAX_SCALE, MIN_SCALE, TEXT_SIZES, breakpoint_for, clamp_scale, scale_font_sizes,
    scale_px, window_factor,
)


class BreakpointTests(unittest.TestCase):
    def test_breakpoints(self):
        self.assertEqual(breakpoint_for(0), "compact")
        self.assertEqual(breakpoint_for(899), "compact")
        self.assertEqual(breakpoint_for(900), "medium")
        self.assertEqual(breakpoint_for(1279), "medium")
        self.assertEqual(breakpoint_for(1280), "wide")
        self.assertEqual(breakpoint_for(1700), "xwide")

    def test_window_factor_shrinks_small_and_grows_huge_windows(self):
        self.assertLess(window_factor(700), 1.0)
        self.assertEqual(window_factor(1440), 1.0)
        self.assertGreater(window_factor(2560), 1.0)


class FontScaleTests(unittest.TestCase):
    def test_clamp_handles_bad_values(self):
        self.assertEqual(clamp_scale("nonsense"), 1.0)
        self.assertEqual(clamp_scale(None), 1.0)
        self.assertEqual(clamp_scale(float("nan")), 1.0)
        self.assertEqual(clamp_scale(99), MAX_SCALE)
        self.assertEqual(clamp_scale(0.01), MIN_SCALE)
        self.assertEqual(clamp_scale("1.15"), 1.15)   # QSettings returns strings

    def test_scale_px_has_a_readable_floor(self):
        self.assertEqual(scale_px(10, 0.8), 9)
        self.assertEqual(scale_px(13, 1.3), 17)

    def test_stylesheet_font_sizes_are_rewritten(self):
        css = "QLabel{font-size: 13px; padding: 13px} X{font-size:10px}"
        out = scale_font_sizes(css, 1.3)
        self.assertIn("font-size: 17px", out)
        self.assertIn("font-size: 13px}", out)          # 10px -> 13px
        self.assertIn("padding: 13px", out)             # only fonts change
        self.assertEqual(scale_font_sizes(css, 1.0), css)

    def test_presets_are_in_range(self):
        for value in TEXT_SIZES.values():
            self.assertEqual(clamp_scale(value), value)
        self.assertEqual(TEXT_SIZES["Default"], 1.0)


if __name__ == "__main__":
    unittest.main()
