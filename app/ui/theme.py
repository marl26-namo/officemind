"""Design tokens, theme manager and the global Qt stylesheet."""
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPixmap

from .scale import clamp_scale, scale_font_sizes, scale_px, window_factor

_UI_ASSETS = Path(__file__).resolve().parents[2] / "assets" / "ui"

DEFAULT = {
    "bg": "#f4f4f7", "sidebar": "#ffffff", "surface": "#ffffff",
    "surface2": "#f3f3f6", "surface3": "#e6e6ec",
    "border": "#e3e3e9", "border_strong": "#cdcdd6",
    "text": "#16161a", "text2": "#585863", "text3": "#8a8a96",
    "accent": "#f4553f", "accent_hover": "#e2432d", "accent_soft": "#ffe8e4",
    "ok": "#059669", "warn": "#d97706", "err": "#dc2626",
    "info": "#2563eb", "violet": "#7c3aed",
    "canvas": "#f7f7fa", "grid": "#d6d6de", "node": "#ffffff",
    "port": "#8a8a96", "edge": "#9d9daa",
}

class ThemeManager(QObject):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.t = dict(DEFAULT)
        self.text_pref = 1.0        # the user's "Text size" choice
        self.window_scale = 1.0     # shrinks / grows text with the window width
        self.branding = None        # an app.services.branding.Branding, when a project has one
        self.logo = None            # QPixmap of the organisation logo, when one is set

    @property
    def font_scale(self) -> float:
        return clamp_scale(self.text_pref * self.window_scale)

    def px(self, size: float, minimum: int = 9) -> int:
        """Pixel size for painted text and fixed-height rows, scaled like the stylesheet."""
        return scale_px(size, self.font_scale, minimum)

    def set_text_size(self, pref: float):
        pref = clamp_scale(pref)
        if abs(pref - self.text_pref) < 0.001:
            return
        self.text_pref = pref
        self.changed.emit("dark")

    def set_window_width(self, width: int):
        """Called on window resize; only re-styles when a breakpoint is crossed."""
        factor = window_factor(width)
        if abs(factor - self.window_scale) < 0.001:
            return
        self.window_scale = factor
        self.changed.emit("dark")

    # -- organisation branding ---------------------------------------------
    def _apply_colors(self) -> None:
        base = dict(DEFAULT)
        if self.branding is not None:
            overrides = self.branding.clean_colors()
            for key, value in overrides.items():
                if key in base:
                    base[key] = value
        self.t = base

    def set_branding(self, branding) -> None:
        """Apply an organisation's name, logo and colours everywhere."""
        self.branding = branding
        self._apply_colors()
        self.logo = None
        if branding is not None and branding.logo:
            pixmap = QPixmap()
            if pixmap.loadFromData(branding.logo):
                self.logo = pixmap
        self.changed.emit("dark")

    def __getitem__(self, key: str) -> str:
        return self.t[key]

    def color(self, key: str) -> QColor:
        return QColor(self.t[key])


theme = ThemeManager()


def rgba(hex_color: str, pct: int) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {pct}%)"


def _base_stylesheet(t: dict) -> str:
    return f"""
* {{
    font-family: "Inter", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Noto Sans", sans-serif;
    font-size: 13px; color: {t['text']}; outline: 0;
}}
QWidget#Root {{ background: {t['bg']}; }}
QMainWindow {{ background: {t['bg']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QToolTip {{ background: {t['surface3']}; color: {t['text']}; border: 1px solid {t['border_strong']};
    border-radius: 6px; padding: 5px 8px; }}

/* ---------- frames ---------- */
QFrame#Sidebar {{ background: {t['sidebar']}; border-right: 1px solid {t['border']}; }}
QFrame#TopBar {{ background: {t['sidebar']}; border-bottom: 1px solid {t['border']}; }}
QFrame#SubBar {{ background: {t['sidebar']}; border-bottom: 1px solid {t['border']}; }}
QFrame#Card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 14px; }}
QFrame#CardFlat {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 0px; }}
QFrame#SidePanel {{ background: {t['surface']}; border-left: 1px solid {t['border']}; }}
QFrame#FloatBar {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#LogStrip {{ background: {t['surface']}; border-top: 1px solid {t['border']}; }}
QFrame#Divider {{ background: {t['border']}; border: none; }}
QFrame#Bubble[who="assistant"] {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 14px; }}
QFrame#Bubble[who="user"] {{ background: {t['accent']}; border: none; border-radius: 14px; }}
QFrame#Bubble[who="user"] QLabel {{ color: #ffffff; }}
QFrame#PlanStep {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QFrame#Callout {{ background: {t['accent_soft']}; border: 1px solid {rgba(t['accent'], 35)}; border-radius: 12px; }}
QFrame#WizardCard {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 22px; }}
QFrame#SummaryBox {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 14px; }}
QFrame#Field {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#Field[state="focus"] {{ background: {t['surface']}; border: 1px solid {t['accent']}; }}
QFrame#Field[state="invalid"] {{ border: 1px solid {t['err']}; }}
QFrame#Field QLineEdit {{ background: transparent; border: none; padding: 0px 2px; font-size: 13px; }}

/* ---------- labels ---------- */
QLabel[role="title"] {{ font-size: 24px; font-weight: 700; }}
QLabel[role="subtitle"] {{ color: {t['text2']}; font-size: 13px; }}
QLabel[role="h2"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="h3"] {{ font-size: 13px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {t['text2']}; }}
QLabel[role="caption"] {{ color: {t['text3']}; font-size: 11px; }}
QLabel[role="section"] {{ color: {t['text3']}; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="authTitle"] {{ font-size: 32px; font-weight: 800; }}
QLabel[role="fieldLabel"] {{ color: {t['text2']}; font-size: 12px; font-weight: 600; }}
QLabel#ArtTitle {{ color: #ffffff; font-size: 22px; font-weight: 700; background: transparent; }}
QLabel#ArtText {{ color: rgba(255, 255, 255, 88%); font-size: 13px; background: transparent; }}
QLabel[role="authEyebrow"] {{ color: {t['accent']}; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="error"] {{ color: {t['err']}; font-size: 12px; }}
QLabel[role="stat"] {{ font-size: 28px; font-weight: 700; }}
QLabel[role="brand"] {{ font-size: 16px; font-weight: 700; }}
QLabel[executionStatus="ok"] {{ color: {t['ok']}; font-weight: 600; }}
QLabel[executionStatus="err"] {{ color: {t['err']}; font-weight: 600; }}
QLabel[executionStatus="warn"] {{ color: {t['warn']}; font-weight: 600; }}
QLabel[executionStatus="info"] {{ color: {t['info']}; font-weight: 600; }}
QLabel[badge] {{ border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600; }}
QLabel[badge="neutral"] {{ background: {t['surface3']}; color: {t['text2']}; }}
QLabel[badge="ok"] {{ background: {rgba(t['ok'], 16)}; color: {t['ok']}; }}
QLabel[badge="warn"] {{ background: {rgba(t['warn'], 16)}; color: {t['warn']}; }}
QLabel[badge="err"] {{ background: {rgba(t['err'], 16)}; color: {t['err']}; }}
QLabel[badge="info"] {{ background: {rgba(t['info'], 16)}; color: {t['info']}; }}
QLabel[badge="accent"] {{ background: {rgba(t['accent'], 16)}; color: {t['accent']}; }}
QLabel[badge="violet"] {{ background: {rgba(t['violet'], 16)}; color: {t['violet']}; }}

/* ---------- buttons ---------- */
QPushButton {{
    background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 9px;
    padding: 7px 14px; font-weight: 500;
}}
QPushButton:hover {{ background: {t['surface3']}; }}
QPushButton:disabled {{ color: {t['text3']}; }}
QPushButton[variant="primary"] {{ background: {t['accent']}; border: none; color: #ffffff; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {t['accent_hover']}; }}
QPushButton[variant="primary"]:disabled {{ background: {t['surface3']}; color: {t['text3']}; }}
QPushButton[variant="success"] {{ background: {t['ok']}; border: none; color: #ffffff; font-weight: 600; }}
QPushButton[variant="success"]:hover {{ background: {rgba(t['ok'], 85)}; }}
QPushButton[variant="danger"] {{ background: {rgba(t['err'], 14)}; border: none; color: {t['err']}; font-weight: 600; }}
QPushButton[variant="danger"]:hover {{ background: {rgba(t['err'], 24)}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: none; color: {t['text2']}; }}
QPushButton[variant="ghost"]:hover {{ background: {t['surface2']}; color: {t['text']}; }}
QPushButton[variant="icon"] {{ background: transparent; border: none; padding: 0px; border-radius: 9px; }}
QPushButton[variant="icon"]:hover {{ background: {t['surface2']}; }}
QPushButton[variant="icon"]:checked {{ background: {t['accent_soft']}; }}
QPushButton#EdgeToggle {{
    background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 13px;
    padding: 0px;
}}
QPushButton#EdgeToggle:hover {{ background: {t['accent_soft']}; border-color: {t['accent']}; }}
QPushButton[variant="chip"] {{
    background: transparent; border: 1px solid {t['border']}; border-radius: 15px;
    padding: 5px 13px; color: {t['text2']}; font-weight: 500;
}}
QPushButton[variant="chip"]:hover {{ background: {t['surface2']}; }}
QPushButton[variant="chip"]:checked {{ background: {t['text']}; color: {t['bg']}; border-color: {t['text']}; }}
QPushButton[variant="tab"] {{
    background: transparent; border: none; border-radius: 8px; padding: 6px 14px; color: {t['text2']}; font-weight: 500;
}}
QPushButton[variant="tab"]:checked {{ background: {t['surface3']}; color: {t['text']}; }}
QPushButton#NavButton {{
    background: transparent; border: none; border-radius: 9px; padding: 9px 12px;
    text-align: left; color: {t['text2']}; font-weight: 500;
}}
QPushButton#NavButton[collapsed="true"] {{ padding-left: 0px; padding-right: 0px; text-align: center; }}
QPushButton#NavButton:hover {{ background: {t['surface2']}; color: {t['text']}; }}
QPushButton#NavButton:checked {{ background: {t['accent_soft']}; color: {t['accent']}; font-weight: 600; }}
QPushButton[variant="outline"] {{
    background: transparent; border: 1px solid {t['border_strong']}; border-radius: 10px;
    padding: 8px 18px; color: {t['text']}; font-weight: 600;
}}
QPushButton[variant="outline"]:hover {{ border-color: {t['accent']}; background: {t['accent_soft']}; }}
QPushButton#AuthPrimary {{ border-radius: 12px; font-size: 14px; padding: 0px 20px; }}
QPushButton#LinkButton {{
    background: transparent; border: none; padding: 0px; color: {t['accent']}; font-weight: 600;
}}
QPushButton#LinkButton:hover {{ color: {t['accent_hover']}; }}
QPushButton#ChoiceCard, QPushButton#AppTile {{
    background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 14px;
    padding: 0px; text-align: left;
}}
QPushButton#AppTile {{ border-radius: 12px; }}
QPushButton#ChoiceCard:hover, QPushButton#AppTile:hover {{ background: {t['surface3']}; border-color: {t['accent']}; }}
QPushButton#ChoiceCard:checked, QPushButton#AppTile:checked {{ background: {t['accent_soft']}; border: 1px solid {t['accent']}; }}
QPushButton#WizardTab {{
    background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0px;
    padding: 10px 16px; color: {t['text3']}; font-weight: 600;
}}
QPushButton#WizardTab:hover {{ color: {t['text']}; }}
QPushButton#WizardTab:checked {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; }}
QPushButton#WizardTab:disabled {{ color: {t['border_strong']}; }}
QToolButton#NavGroupButton {{
    background: transparent; border: none; border-radius: 8px; padding: 8px 10px;
    text-align: left; color: {t['text3']}; font-size: 10px; font-weight: 700;
}}
QToolButton#NavGroupButton:hover {{ background: {t['surface2']}; color: {t['text']}; }}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit {{
    background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 10px;
    padding: 8px 11px; selection-background-color: {t['accent']}; selection-color: #ffffff;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {t['accent']}; }}
QLineEdit#Bare {{ background: transparent; border: none; padding: 6px 4px; }}
QLineEdit#PathField, QLineEdit#PathField:focus {{
    background: transparent; border: none; padding: 0px; color: {t['text3']}; font-size: 11px;
}}
QPlainTextEdit#LogView {{ background: {t['surface']}; border: none; border-radius: 0; font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", monospace; font-size: 12px; }}
QComboBox {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 9px; padding: 6px 11px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{(_UI_ASSETS / 'chevron-down.svg').as_posix()}"); width: 14px; height: 14px; }}
QComboBox#FieldCombo {{ border-radius: 12px; padding: 0px 14px; min-height: 44px; }}
QComboBox#FieldCombo:hover, QComboBox#FieldCombo:focus {{ border: 1px solid {t['accent']}; }}
QComboBox QAbstractItemView {{
    background: {t['surface']}; border: 1px solid {t['border']}; padding: 4px;
    selection-background-color: {t['surface3']}; selection-color: {t['text']};
}}
QProgressBar {{ background: {t['surface3']}; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}

/* ---------- lists & tables ---------- */
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 9px 10px; border-radius: 9px; margin: 1px 0px; }}
QListWidget::item:hover {{ background: {t['surface2']}; }}
QListWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}
QListWidget#MailList::item {{ padding: 0px; border-radius: 10px; margin: 2px 6px; }}
QTableWidget {{
    background: {t['surface']}; border: none; gridline-color: transparent;
    selection-background-color: {t['surface2']}; selection-color: {t['text']};
}}
QTableWidget::item {{ padding: 0px 10px; border-bottom: 1px solid {t['border']}; }}
QTableWidget::item:selected {{ background: {t['surface2']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {t['surface']}; color: {t['text3']}; border: none; border-bottom: 1px solid {t['border']};
    padding: 10px 10px; font-size: 11px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {t['surface']}; border: none; }}

/* ---------- scrollbars, menus, splitter ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['surface3']}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {t['border_strong']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['surface3']}; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenu {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['surface2']}; }}
QSplitter::handle {{ background: {t['border']}; }}
QStatusBar {{ background: {t['sidebar']}; color: {t['text3']}; border-top: 1px solid {t['border']}; }}
"""


def stylesheet(t: dict, font_scale: float | None = None) -> str:
    """The global stylesheet with every font size scaled for text size and window width."""
    scale = theme.font_scale if font_scale is None else font_scale
    return scale_font_sizes(_base_stylesheet(t), scale)
