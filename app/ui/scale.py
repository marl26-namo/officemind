"""Qt-free sizing rules: breakpoints and font scaling.

Kept free of Qt so the rules can be unit-tested anywhere.

Effective font scale = the user's "Text size" choice x a window factor that
shrinks text a little in small windows and grows it a little in very large
ones. The window factor changes in steps (not continuously) so the global
stylesheet is only rebuilt when a window crosses a breakpoint.
"""
from __future__ import annotations

import re

# (name, minimum window width)
BREAKPOINTS = (("compact", 0), ("medium", 900), ("wide", 1280), ("xwide", 1700))
WINDOW_FACTOR = {"compact": 0.92, "medium": 1.0, "wide": 1.0, "xwide": 1.08}

TEXT_SIZES = {"Small": 0.9, "Default": 1.0, "Large": 1.15, "Extra large": 1.3}
MIN_SCALE, MAX_SCALE = 0.8, 1.6

_FONT_SIZE = re.compile(r"font-size:\s*(\d+(?:\.\d+)?)px")


def breakpoint_for(width: int) -> str:
    name = BREAKPOINTS[0][0]
    for key, minimum in BREAKPOINTS:
        if width >= minimum:
            name = key
    return name


def window_factor(width: int) -> float:
    return WINDOW_FACTOR[breakpoint_for(width)]


def clamp_scale(value: float) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 1.0
    if value != value:          # NaN
        return 1.0
    return max(MIN_SCALE, min(MAX_SCALE, value))


def scale_px(size: float, scale: float, minimum: int = 9) -> int:
    """A pixel size scaled for the current text size, never below ``minimum``."""
    return max(minimum, int(round(size * clamp_scale(scale))))


def scale_font_sizes(css: str, scale: float) -> str:
    """Rewrite every ``font-size: Npx`` in a stylesheet for the given scale."""
    scale = clamp_scale(scale)
    if abs(scale - 1.0) < 0.005:
        return css
    return _FONT_SIZE.sub(lambda m: f"font-size: {scale_px(float(m.group(1)), scale)}px", css)
