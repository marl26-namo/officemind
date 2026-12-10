"""Organisation branding kept in one ``.ofms`` file (OfficeMind settings).

The file is a small, readable JSON document. It holds the organisation name,
the logo and colour overrides for the whole interface. It is not secret, so it needs no password. It lives in the
workspace ``settings`` folder, which is included in every ``.omb`` backup, and
it can also be exported and imported on its own.

Plain Python, no Qt.
"""
from __future__ import annotations

import base64
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

BRANDING_EXTENSION = ".ofms"
BRANDING_FILE = "branding.ofms"
FORMAT = "officemind-settings"
VERSION = 1
MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024

# Every colour the interface uses. Keep this list in step with theme.DEFAULT.
COLOR_TOKENS = (
    "bg", "sidebar", "surface", "surface2", "surface3",
    "border", "border_strong",
    "text", "text2", "text3",
    "accent", "accent_hover", "accent_soft",
    "ok", "warn", "err", "info", "violet",
    "canvas", "grid", "node", "port", "edge",
)

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# The colour editors, grouped by the part of the screen they change.
COLOR_GROUPS = (
    ("Window and panels", ("bg", "sidebar", "surface", "surface2", "surface3", "canvas")),
    ("Lines", ("border", "border_strong", "grid")),
    ("Text", ("text", "text2", "text3")),
    ("Accent", ("accent", "accent_hover", "accent_soft", "violet")),
    ("Status", ("ok", "warn", "err", "info")),
    ("Workflow canvas", ("node", "port", "edge")),
)


class BrandingError(Exception):
    """The settings file could not be read or written."""


def _logo_problem(data: bytes) -> str:
    if not data:
        return "The logo file is empty."
    if len(data) > MAX_LOGO_BYTES:
        return "The logo is larger than 2 MB. Use a smaller image."
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ""
    if data.startswith(b"\xff\xd8\xff"):
        return ""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ""
    return "Use a PNG, JPEG or WebP image for the logo."


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with open(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@dataclass
class Branding:
    """An organisation's look: name, logo and colour overrides."""

    organisation: str = ""
    brand_color: str = ""
    colors: dict[str, str] = field(default_factory=dict)
    logo: bytes = b""
    logo_name: str = ""

    # -- cleanup ---------------------------------------------------------
    def clean_colors(self) -> dict[str, str]:
        """Only known tokens with a valid ``#rrggbb`` value."""
        clean: dict[str, str] = {}
        for key, value in (self.colors or {}).items():
            if key in COLOR_TOKENS and isinstance(value, str) and _HEX.match(value.strip()):
                clean[key] = value.strip().lower()
        return clean

    @property
    def is_default(self) -> bool:
        return not (self.organisation or self.logo or self.brand_color
                    or self.clean_colors())

    # -- file format -----------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "version": VERSION,
            "organisation": self.organisation.strip(),
            "brand_color": self.brand_color.lower(),
            "colors": self.clean_colors(),
            "logo": ({"name": Path(self.logo_name).name if self.logo_name else "logo.png",
                      "type": "base64",
                      "data": base64.b64encode(self.logo).decode("ascii")}
                     if self.logo else None),
        }

    @classmethod
    def from_dict(cls, data) -> "Branding":
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise BrandingError("This is not an OfficeMind settings file (.ofms).")
        try:
            version = int(data.get("version", 1))
        except (TypeError, ValueError) as exc:
            raise BrandingError("The settings file version is not valid.") from exc
        if version > VERSION:
            raise BrandingError(
                "This settings file comes from a newer OfficeMind version.")
        logo = b""
        name = ""
        raw_logo = data.get("logo")
        if isinstance(raw_logo, dict) and raw_logo.get("data"):
            try:
                logo = base64.b64decode(str(raw_logo["data"]), validate=True)
            except (ValueError, TypeError) as exc:
                raise BrandingError("The logo in the settings file is damaged.") from exc
            problem = _logo_problem(logo)
            if problem:
                raise BrandingError(problem)
            name = str(raw_logo.get("name") or "logo.png")
        colors = data.get("colors") if isinstance(data.get("colors"), dict) else {}
        brand_color = str(data.get("brand_color") or "")
        if not _HEX.match(brand_color.strip()):
            brand_color = ""
        return cls(organisation=str(data.get("organisation") or "")[:120],
                   brand_color=brand_color.strip().lower(),
                   colors={str(k): str(v) for k, v in colors.items()},
                   logo=logo, logo_name=name)

    def save(self, path: Path | str) -> Path:
        """Write the settings file. Adds ``.ofms`` when the name has no suffix."""
        path = Path(path)
        if path.suffix.lower() != BRANDING_EXTENSION:
            path = path.with_suffix(BRANDING_EXTENSION)
        body = json.dumps(self.to_dict(), indent=2, sort_keys=True).encode("utf-8")
        try:
            _atomic_write(path, body)
        except OSError as exc:
            raise BrandingError(f"The settings file could not be saved: {exc}") from exc
        return path

    @classmethod
    def load(cls, path: Path | str) -> "Branding":
        path = Path(path)
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise BrandingError("The settings file is too large.")
            data = json.loads(path.read_text(encoding="utf-8"))
        except BrandingError:
            raise
        except OSError as exc:
            raise BrandingError(f"The settings file could not be read: {exc}") from exc
        except ValueError as exc:
            raise BrandingError("The settings file is damaged.") from exc
        return cls.from_dict(data)


# -- one colour into a whole palette -------------------------------------
def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    text = color.strip().lstrip("#")
    return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _rgb_to_hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(round(_clamp(value) * 255) for value in rgb)


def _rgb_to_hsl(rgb) -> tuple[float, float, float]:
    r, g, b = rgb
    high, low = max(rgb), min(rgb)
    light = (high + low) / 2
    if high == low:
        return 0.0, 0.0, light
    delta = high - low
    sat = delta / (2 - high - low) if light > 0.5 else delta / (high + low)
    if high == r:
        hue = ((g - b) / delta) % 6
    elif high == g:
        hue = (b - r) / delta + 2
    else:
        hue = (r - g) / delta + 4
    return hue / 6, sat, light


def _hsl_to_hex(hue: float, sat: float, light: float) -> str:
    if sat <= 0:
        return _rgb_to_hex((light, light, light))
    q = light * (1 + sat) if light < 0.5 else light + sat - light * sat
    p = 2 * light - q

    def channel(t: float) -> float:
        t %= 1
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p

    return _rgb_to_hex((channel(hue + 1 / 3), channel(hue), channel(hue - 1 / 3)))


def _contrast_with_white(color: str) -> float:
    def channel(value: float) -> float:
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(value) for value in _hex_to_rgb(color))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return 1.05 / (luminance + 0.05)


def _mix(first: str, second: str, part: float) -> str:
    a, b = _hex_to_rgb(first), _hex_to_rgb(second)
    return _rgb_to_hex(tuple(x + (y - x) * part for x, y in zip(a, b)))


def palette_from_color(color: str) -> dict[str, str]:
    """Build every interface colour from one company colour.

    The company colour becomes the accent. The window stays white, with a
    light tint of the company colour on the panels and the lines. A very light
    colour is made darker, so white text on buttons stays easy to read.
    """
    if not isinstance(color, str) or not _HEX.match(color.strip()):
        raise BrandingError("Use a colour like #1f6feb for the company colour.")
    color = color.strip().lower()
    hue, sat, light = _rgb_to_hsl(_hex_to_rgb(color))
    accent_light = min(max(light, 0.30), 0.55)
    accent = _hsl_to_hex(hue, max(sat, 0.45), accent_light)
    # Keep white text on the accent easy to read.
    while _contrast_with_white(accent) < 3.2 and accent_light > 0.24:
        accent_light -= 0.04
        accent = _hsl_to_hex(hue, max(sat, 0.45), accent_light)
    neutral_sat = min(sat, 0.16)
    surface = "#ffffff"
    return {
        "bg": _hsl_to_hex(hue, neutral_sat * 0.5, 0.965),
        "sidebar": surface,
        "surface": surface,
        "surface2": _hsl_to_hex(hue, neutral_sat, 0.955),
        "surface3": _hsl_to_hex(hue, neutral_sat, 0.925),
        "border": _hsl_to_hex(hue, neutral_sat, 0.90),
        "border_strong": _hsl_to_hex(hue, neutral_sat, 0.80),
        "text": _hsl_to_hex(hue, min(sat, 0.12), 0.10),
        "text2": _hsl_to_hex(hue, min(sat, 0.08), 0.35),
        "text3": _hsl_to_hex(hue, min(sat, 0.08), 0.55),
        "accent": accent,
        "accent_hover": _hsl_to_hex(hue, max(sat, 0.45), max(accent_light - 0.07, 0.18)),
        "accent_soft": _mix(surface, accent, 0.12),
        "ok": "#059669", "warn": "#d97706", "err": "#dc2626", "info": "#2563eb",
        "violet": "#7c3aed",
        "canvas": _hsl_to_hex(hue, neutral_sat * 0.5, 0.975),
        "grid": _hsl_to_hex(hue, neutral_sat, 0.91),
        "node": surface,
        "port": _hsl_to_hex(hue, min(sat, 0.10), 0.55),
        "edge": _hsl_to_hex(hue, neutral_sat, 0.66),
    }


def set_logo(branding: Branding, data: bytes, name: str = "logo.png") -> None:
    """Use ``data`` as the logo, or raise ``BrandingError`` with a clear reason."""
    problem = _logo_problem(data)
    if problem:
        raise BrandingError(problem)
    branding.logo = bytes(data)
    branding.logo_name = Path(name).name[:80]


# -- workspace helpers ---------------------------------------------------
def settings_path(workspace) -> Path:
    """Where this workspace keeps its ``.ofms`` file (inside the backup)."""
    return Path(workspace.path) / "settings" / BRANDING_FILE


def load_workspace(workspace) -> Branding:
    """The workspace branding, or the OfficeMind default when there is none."""
    if workspace is None:
        return Branding()
    path = settings_path(workspace)
    if not path.is_file():
        return Branding()
    try:
        return Branding.load(path)
    except BrandingError:
        return Branding()


def save_workspace(workspace, branding: Branding) -> Path:
    if workspace is None:
        raise BrandingError("Open a project first, then save the settings.")
    return branding.save(settings_path(workspace))
