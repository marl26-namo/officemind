"""Built-in vector icons plus node and integration icons.

UI icons are drawn from inline SVG paths and re-colored per theme. Node icons
prefer a configured image in assets/nodes_icons, then a brand SVG, then a
neutral colored monogram tile.
"""
from functools import lru_cache
from pathlib import Path
import re
import uuid

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImageReader, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..data.integrations import CATALOG
from .theme import theme

ASSET_DIR = Path(__file__).resolve().parents[2] / "assets"
BRAND_DIR = ASSET_DIR / "brands"
NODE_ICONS_DIR = ASSET_DIR / "nodes_icons"
APP_ICON_PATH = ASSET_DIR / "officemind.svg"
NODE_ICON_FILES = {
    "whatsapp": "whatsapp.png",
    "slack": "icons8-slack-24.png",
    "telegram": "telegram_icon.png",
    "plugin_gmail": "google.png",
    "plugin_gdrive": "google-drive.png",
    "plugin_gsheets": "sheet.png",
    "plugin_gcalendar": "google_calendar.png",
    "plugin_outlook": "outlook.png",
    "gmail": "google.png",
    "gdrive": "google-drive.png",
    "gdocs": "googledocs.png",
    "gsheets": "sheet.png",
    "gcalendar": "google_calendar.png",
    "outlook": "outlook.png",
}

PATHS = {
    "plug": '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h5v-6h4v6h5V10"/>',
    "grid": '<rect x="4" y="4" width="7" height="7" rx="1.6"/><rect x="13" y="4" width="7" height="7" rx="1.6"/><rect x="4" y="13" width="7" height="7" rx="1.6"/><rect x="13" y="13" width="7" height="7" rx="1.6"/>',
    "workflow": '<rect x="3" y="3" width="6" height="6" rx="1.5"/><rect x="15" y="15" width="6" height="6" rx="1.5"/><path d="M9 6h3a3 3 0 0 1 3 3v6"/>',
    "sparkles": '<path d="M11 3l1.9 5.1L18 10l-5.1 1.9L11 17l-1.9-5.1L4 10l5.1-1.9z"/><path d="M19 15v5M16.5 17.5h5"/>',
    "store": '<path d="M4 9l1-5h14l1 5"/><path d="M4 9a2.5 2.5 0 0 0 5 0 3 3 0 0 0 6 0 2.5 2.5 0 0 0 5 0"/><path d="M5 12v8h14v-8"/>',
    "file": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 13h6M9 17h6"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2.2"/><path d="M3.5 7.5l8.5 6 8.5-6"/>',
    "inbox": '<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h5l1 3h6l1-3h5"/>',
    "chart": '<path d="M4 20h16"/><path d="M7 16v-5M12 16V6M17 16v-8"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
    "tick": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2.2"/><circle cx="9" cy="17" r="2.2"/>',
    "gear": '<path d="M19.14 12.94c.04-.3.06-.61.06-.94s-.02-.64-.07-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.61-.22l-2.39.96a7.3 7.3 0 0 0-1.63-.94l-.36-2.54A.49.49 0 0 0 13.88 2h-3.76a.49.49 0 0 0-.49.42L9.27 4.96c-.59.23-1.13.55-1.63.94l-2.39-.96a.5.5 0 0 0-.61.22L2.72 8.48a.5.5 0 0 0 .12.64l2.03 1.58c-.05.3-.07.61-.07.94s.02.64.07.94l-2.03 1.58a.5.5 0 0 0-.12.64l1.92 3.32c.13.22.39.31.61.22l2.39-.96c.5.39 1.04.71 1.63.94l.36 2.54c.04.24.25.42.49.42h3.76c.24 0 .45-.18.49-.42l.36-2.54c.59-.23 1.13-.55 1.63-.94l2.39.96c.22.09.48 0 .61-.22l1.92-3.32a.5.5 0 0 0-.12-.64zM12 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "logout": '<path d="M10 17l5-5-5-5"/><path d="M15 12H3"/><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6"/>',
    "play": '<path d="M8 5v14l11-7z"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
    "bell": '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 21h4"/>',
    "bolt": '<path d="M13 3L5 13.5h6L10 21l8-10.5h-6z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "code": '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>',
    "branch": '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="12" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10M16 12H9a3 3 0 0 1-3-3"/>',
    "bot": '<rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 4v4"/><circle cx="9" cy="13.5" r="1.1"/><circle cx="15" cy="13.5" r="1.1"/>',
    "send": '<path d="M21 3L10.5 13.5"/><path d="M21 3l-6.5 18-4-7.5L3 9.5z"/>',
    "upload": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v4h16v-4"/>',
    "download": '<path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 16v4h16v-4"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3.2 3 3.2 15 0 18M12 3c-3.2 3-3.2 15 0 18"/>',
    "bank": '<path d="M3 9l9-5 9 5z"/><path d="M5.5 11.5v6M10 11.5v6M14 11.5v6M18.5 11.5v6M3 20.5h18"/>',
    "chat": '<path d="M4 5h16v11H9.5L5 20v-4H4z"/>',
    "calc": '<rect x="5" y="3" width="14" height="18" rx="2.2"/><path d="M8 7h8M8 12h2M12 12h4M8 16h2M12 16h4"/>',
    "pen": '<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2.2"/><path d="M3 10h18M9 10v10"/>',
    "slides": '<rect x="3" y="4" width="18" height="12" rx="2.2"/><path d="M12 16v4M8 20h8"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-left": '<path d="M15 6l-6 6 6 6"/>',
    "arrow-right": '<path d="M4 12h16M14 6l6 6-6 6"/>',
    "arrow-left": '<path d="M20 12H4M10 6l-6 6 6 6"/>',
    "eye": '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="M3 3l18 18"/><path d="M6.6 6.6A17 17 0 0 0 2 12s3.6 7 10 7a9.6 9.6 0 0 0 4.4-1M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "trend-up": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="M16 5.2a3.2 3.2 0 0 1 0 5.6M18 14.3c1.8.8 3 2.6 3 4.7"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
    "alert": '<path d="M12 3.5l10 17H2z"/><path d="M12 10v4.5M12 17.5v.1"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.5-3.5L4 9"/><path d="M4 4v5h5"/><path d="M4 13a8 8 0 0 0 14.5 3.5L20 15"/><path d="M20 20v-5h-5"/>',
    "folder": '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H10l2 2.5h7.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/>',
    "shield": '<path d="M12 3l8 3v6c0 4.5-3.2 7.8-8 9-4.8-1.2-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "key": '<circle cx="8" cy="15" r="3.5"/><path d="M10.5 12.5L20 3M16 7l3 3"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "card": '<rect x="3" y="5" width="18" height="14" rx="2.2"/><path d="M3 10h18M7 15h4"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18c1.4 0 2-1 1.6-2-.5-1.3.2-2.5 1.6-2.5H17a4 4 0 0 0 4-4C21 6.5 17 3 12 3z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7" r="1"/><circle cx="15" cy="7.5" r="1"/>',
    "dots": '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
    "filter": '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    "paperclip": '<path d="M20 11.5l-8 8a5 5 0 0 1-7-7l9-9a3.3 3.3 0 0 1 4.7 4.7l-9 9a1.7 1.7 0 0 1-2.4-2.4l8-8"/>',
    "note": '<path d="M5 4h14v11l-5 5H5z"/><path d="M14 20v-5h5"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "zoom-in": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5M11 8.5v5M8.5 11h5"/>',
    "zoom-out": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5M8.5 11h5"/>',
    "wand": '<path d="M5 19L15 9"/><path d="M14 4l1 2.5L17.5 7.5 15 8.5 14 11l-1-2.5-2.5-1L13 6.5z"/><path d="M19 13v3M17.5 14.5h3"/>',
    "scan": '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M4 12h16"/>',
    "star": '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.9l-5.2 2.8 1-5.9L3.5 9.7l5.9-.8z"/>',
    "reply": '<path d="M9 8L4 13l5 5"/><path d="M4 13h9a7 7 0 0 1 7 7"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7l1 13h9l1-13"/><path d="M10 11v5M14 11v5"/>',
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v10h14V9M10 13h4"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.2"/>',
    "pin": '<path d="M12 21v-6M8 4h8l-1 6 3 3H6l3-3z"/>',
    "database": '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "panel-left": '<rect x="3" y="4" width="18" height="16" rx="2.2"/><path d="M9 4v16"/>',
}


def _svg(name: str, color: str, stroke: float = 1.8) -> bytes:
    inner = PATHS.get(name, PATHS["dots"])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round">{inner}</svg>'
    ).encode()


@lru_cache(maxsize=1024)
def pixmap(name: str, color: str, size: int = 18) -> QPixmap:
    px = QPixmap(size * 2, size * 2)
    px.setDevicePixelRatio(2)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(_svg(name, color))).render(p, QRectF(0, 0, size, size))
    p.end()
    return px


def icon(name: str, color: str | None = None, size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color or theme["text2"], size))


def app_icon() -> QIcon:
    return QIcon(str(APP_ICON_PATH))


def available_node_icons() -> list[str]:
    if not NODE_ICONS_DIR.is_dir():
        return []
    supported = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
    return sorted(
        path.name for path in NODE_ICONS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in supported
    )


def store_node_icon(data: bytes, name: str) -> str:
    if not data or len(data) > 5 * 1024 * 1024:
        raise ValueError("Choose an image no larger than 5 MB.")
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError("The selected file is not a readable image.")
    reader = QImageReader(buffer)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 16_000_000:
        raise ValueError("Choose an image with dimensions no larger than 16 megapixels.")
    image = reader.read()
    buffer.close()
    if image.isNull():
        raise ValueError("The selected file is not a supported image.")

    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem).strip("_")[:40] or "custom"
    filename = f"custom_{stem}_{uuid.uuid4().hex[:10]}.png"
    NODE_ICONS_DIR.mkdir(parents=True, exist_ok=True)
    target = NODE_ICONS_DIR / filename
    if not image.save(str(target), "PNG"):
        raise OSError(f"Could not save icon to {target}.")
    return filename


@lru_cache(maxsize=512)
def _node_pixmap(key: str, size: int) -> QPixmap:
    item = CATALOG.get(key)
    px = QPixmap(size * 2, size * 2)
    px.setDevicePixelRatio(2)
    px.fill(Qt.GlobalColor.transparent)
    node_icon = item.icon if item and item.icon else NODE_ICON_FILES.get(key)
    if node_icon and Path(node_icon).name == node_icon:
        source = QPixmap(str(NODE_ICONS_DIR / node_icon))
        if not source.isNull():
            scaled = source.scaled(
                size * 2,
                size * 2,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(2)
            return scaled
    if item is None:
        return px
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    rect = QRectF(0, 0, size, size)
    if item.core or item.kind == "MCP server":
        g = int(size * 0.8)
        off = (size - g) // 2
        p.drawPixmap(QRect(off, off, g, g), pixmap(item.glyph, item.color, g))
    else:
        svg = BRAND_DIR / f"{key}.svg"
        if svg.exists():
            QSvgRenderer(str(svg)).render(p, rect)
        else:
            _paint_tile(p, rect, item.color, item.mono, size)
    p.end()
    return px


def _paint_tile(p: QPainter, rect: QRectF, color: str, mono: str, size: int) -> None:
    path = QPainterPath()
    path.addRoundedRect(rect, size * 0.24, size * 0.24)
    p.fillPath(path, QColor(color))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(size * (0.34 if len(mono) > 1 else 0.46)))
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, mono)


def tile_pixmap(mono: str, color: str, size: int = 40) -> QPixmap:
    """Rounded colour tile with a monogram, for things not in the node catalog yet."""
    px = QPixmap(size * 2, size * 2)
    px.setDevicePixelRatio(2)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    _paint_tile(p, QRectF(0, 0, size, size), color, mono, size)
    p.end()
    return px


def clear_node_icon_cache() -> None:
    """Call after the catalog changes so renamed or removed entries redraw."""
    _node_pixmap.cache_clear()


def node_pixmap(key: str, size: int = 40) -> QPixmap:
    """Icon for a catalog entry (core glyph, official SVG, or monogram tile)."""
    return _node_pixmap(key, size)
