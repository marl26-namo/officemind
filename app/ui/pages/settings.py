"""Settings: appearance (light/dark), profile, security, notifications, billing."""
from PySide6.QtCore import QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QVBoxLayout, QWidget,
)

from ...services.credentials import delete_provider_key, save_provider_key
from ...data.integrations import CATALOG
from ..icons import node_pixmap
from .approvals import ApprovalsPage
from .documents import DocumentsPage
from .plugin_manager import PluginManagerPage
from .packages import FilePackagesPage
from ..scale import TEXT_SIZES
from ..theme import DARK, LIGHT, theme
from ..responsive import PageMargins
from ..widgets import (
    Avatar, Badge, Card, FadeStackedWidget, IconButton, NavButton, PageHeader,
    Toggle, divider,
    label, scrolled,
)


class ThemeCard(QWidget):
    """Clickable mini preview of a theme."""

    def __init__(self, name: str, title: str):
        super().__init__()
        self.name, self.title = name, title
        self.setFixedSize(220, 150)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        theme.changed.connect(lambda _: self.update())

    def mousePressEvent(self, e):
        theme.set_theme(self.name)

    def paintEvent(self, _):
        t = DARK if self.name == "dark" else LIGHT
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = theme.name == self.name
        p.setPen(QPen(theme.color("accent") if selected else theme.color("border_strong"), 2.4 if selected else 1.2))
        p.setBrush(QColor(t["bg"]))
        p.drawRoundedRect(QRectF(1.5, 1.5, self.width() - 3, 108), 12, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["sidebar"]))
        p.drawRoundedRect(QRectF(10, 10, 44, 90), 8, 8)
        for i in range(4):
            p.setBrush(QColor(t["accent_soft"]) if i == 0 else QColor(t["surface3"]))
            p.drawRoundedRect(QRectF(16, 20 + i * 18, 32, 10), 4, 4)
        p.setBrush(QColor(t["surface"]))
        p.drawRoundedRect(QRectF(64, 10, 70, 42), 8, 8)
        p.drawRoundedRect(QRectF(142, 10, 66, 42), 8, 8)
        p.drawRoundedRect(QRectF(64, 60, 144, 40), 8, 8)
        p.setBrush(QColor(t["accent"]))
        p.drawRoundedRect(QRectF(72, 70, 40, 8), 4, 4)
        p.setBrush(QColor(t["surface3"]))
        p.drawRoundedRect(QRectF(72, 84, 90, 6), 3, 3)
        p.setPen(theme.color("text"))
        f = p.font()
        f.setPixelSize(theme.px(13))
        f.setBold(selected)
        p.setFont(f)
        p.drawText(QRectF(0, 118, self.width(), 24), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                   self.title + ("  ✓" if selected else ""))


def setting_row(title: str, desc: str, control: QWidget) -> QWidget:
    w = QWidget()
    r = QHBoxLayout(w)
    r.setContentsMargins(0, 10, 0, 10)
    c = QVBoxLayout()
    c.setSpacing(2)
    c.addWidget(label(title, "h3"))
    c.addWidget(label(desc, "caption", True))
    r.addLayout(c, 1)
    r.addSpacing(20)
    r.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return w


def section(title: str, sub: str = "") -> Card:
    c = Card(20, 4)
    c.body.addWidget(label(title, "h2"))
    if sub:
        c.body.addWidget(label(sub, "caption"))
    c.body.addSpacing(6)
    return c


def page(*cards: QWidget) -> QWidget:
    w = QWidget()
    col = QVBoxLayout(w)
    col.setContentsMargins(0, 0, 8, 24)
    col.setSpacing(16)
    for c in cards:
        col.addWidget(c)
    col.addStretch()
    return scrolled(w)


class SettingsPage(QWidget):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        PageMargins(self, root)
        root.setSpacing(18)
        root.addWidget(PageHeader(
            "Settings & workspace",
            "Manage preferences, integrations, plugins, documents, and approvals.",
        ))
        self.navigation = QWidget()
        nav_layout = QVBoxLayout(self.navigation)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(6)
        self.stack = FadeStackedWidget()
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = {}
        self.navigation_captions = []
        sections = [
            ("PREFERENCES", [
                ("appearance", "Appearance", "palette", self._appearance),
                ("profile", "Profile", "user", self._profile),
                ("ai_models", "AI Models", "sparkles", self._ai_models),
                ("security", "Security", "shield", self._security),
                ("notifications", "Notifications", "bell", self._notifications),
                ("billing", "Billing", "card", self._billing),
            ]),
            ("WORKSPACE", [
                ("plugins", "Plugin Manager", "code", PluginManagerPage),
                ("connections", "Connections", "link", self._connections),
                ("approvals", "Approvals", "check", ApprovalsPage),
                ("documents", "Documents", "file", DocumentsPage),
                ("packages", "File Packages", "archive", FilePackagesPage),
            ]),
        ]
        page_index = 0
        for caption, items in sections:
            title = label(caption, "section")
            title.setContentsMargins(12, 12, 0, 4)
            self.navigation_captions.append(title)
            nav_layout.addWidget(title)
            for key, text, glyph, build in items:
                button = NavButton(glyph, text)
                self.nav_group.addButton(button)
                self.nav_buttons[key] = button
                button.clicked.connect(
                    lambda _=False, index=page_index: self.stack.setCurrentIndex(index))
                nav_layout.addWidget(button)
                self.stack.addWidget(build())
                page_index += 1
        nav_layout.addStretch()
        root.addWidget(self.stack, 1)
        self.nav_buttons["appearance"].setChecked(True)

    def set_navigation_collapsed(self, collapsed: bool):
        for button in self.nav_buttons.values():
            button.set_collapsed(collapsed)
        for caption in self.navigation_captions:
            caption.setVisible(not collapsed)

    # --- pages ---------------------------------------------------------------
    def _appearance(self) -> QWidget:
        c = section("Theme", "Choose how OfficeMind AI looks. The workflow canvas follows your choice.")
        cards = QHBoxLayout()
        cards.setSpacing(16)
        cards.addWidget(ThemeCard("dark", "Dark"))
        cards.addWidget(ThemeCard("light", "Light"))
        cards.addStretch()
        c.body.addLayout(cards)
        d = section("Display")
        lang = QComboBox()
        lang.addItems(["English", "Français", "Português", "Español", "Kiswahili"])
        dens = QComboBox()
        dens.addItems(["Comfortable", "Compact"])
        d.body.addWidget(setting_row("Language", "Interface language", lang))
        d.body.addWidget(divider())
        text_size = QComboBox()
        text_size.addItems(list(TEXT_SIZES))
        text_size.setCurrentText(min(TEXT_SIZES, key=lambda k: abs(TEXT_SIZES[k] - theme.text_pref)))
        text_size.currentTextChanged.connect(self._set_text_size)
        d.body.addWidget(setting_row(
            "Text size", "Scales text everywhere. It also adapts to the window size.", text_size))
        d.body.addWidget(divider())
        d.body.addWidget(setting_row("Density", "Spacing of lists and tables", dens))
        d.body.addWidget(divider())
        d.body.addWidget(setting_row("Show node labels", "Names under every node on the canvas", Toggle(True)))
        return page(c, d)

    @staticmethod
    def _set_text_size(name: str) -> None:
        scale = TEXT_SIZES.get(name)
        if scale is None:
            return
        QSettings("OfficeMind", "OfficeMindAI").setValue("text_size", scale)
        theme.set_text_size(scale)

    def _profile(self) -> QWidget:
        c = section("Profile", "How you appear to teammates and in approvals.")
        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(Avatar("AM", 56))
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label("Alex M.", "h2"))
        col.addWidget(label("Workspace owner", "caption"))
        top.addLayout(col, 1)
        top.addWidget(IconButton("", "Change photo"))
        c.body.addLayout(top)
        c.body.addSpacing(8)
        for name, val in [("Full name", "Alex M."), ("Email", "alex@company.com"), ("Role", "Finance & Operations")]:
            c.body.addWidget(label(name, "caption"))
            e = QLineEdit(val)
            c.body.addWidget(e)
        return page(c)

    def _connections(self) -> QWidget:
        c = section("Connected accounts", "Credentials are stored encrypted and never shown to the AI.")
        for it in [i for i in CATALOG.values() if i.connected and not i.core]:
            r = QHBoxLayout()
            r.setContentsMargins(0, 8, 0, 8)
            r.setSpacing(12)
            ic = QLabel()
            ic.setPixmap(node_pixmap(it.key, 32))
            ic.setFixedSize(32, 32)
            r.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(label(it.name, "h3"))
            col.addWidget(label("alex@company.com · authorised today", "caption"))
            r.addLayout(col, 1)
            r.addWidget(Badge("Connected", "ok"))
            r.addWidget(IconButton("dots", "", "icon", 16))
            host = QWidget()
            host.setLayout(r)
            c.body.addWidget(host)
        return page(c)

    def _ai_models(self) -> QWidget:
        c = section(
            "AI providers",
            "API keys are stored in Windows Credential Manager and are never written to app settings.",
        )
        for provider, variable in (("Groq", "GROQ_API_KEY"), ("Google Gemini", "GEMINI_API_KEY")):
            row = QHBoxLayout()
            row.setSpacing(8)
            field = QLineEdit()
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setPlaceholderText(f"Enter {provider} API key")
            save = IconButton("check", "Save key", "primary", 14)
            remove = IconButton("trash", "Remove", "danger", 14)
            save.clicked.connect(
                lambda _=False, key=variable, entry=field:
                self._save_ai_key(key, entry.text()))
            remove.clicked.connect(
                lambda _=False, key=variable:
                self._remove_ai_key(key))
            row.addWidget(field, 1)
            row.addWidget(save)
            row.addWidget(remove)
            c.body.addWidget(label(provider, "h3"))
            c.body.addLayout(row)
            c.body.addWidget(divider())
        c.body.addWidget(label(
            "Ollama uses http://127.0.0.1:11434 by default. Configure OLLAMA_URL and "
            "OLLAMA_MODEL as environment variables to use a different local endpoint/model. "
            "Model names can be set with GROQ_MODEL and GEMINI_MODEL, or imported from a "
            "Settings package. Environment values take precedence.",
            "caption", True,
        ))
        return page(c)

    def _save_ai_key(self, variable: str, value: str):
        if not value.strip():
            QMessageBox.warning(self, "AI Models", "Enter an API key before saving.")
            return
        try:
            save_provider_key(variable, value.strip())
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "AI Models", str(exc))
            return
        QMessageBox.information(self, "AI Models", "API key saved in Windows Credential Manager.")

    def _remove_ai_key(self, variable: str):
        try:
            delete_provider_key(variable)
        except OSError as exc:
            QMessageBox.critical(self, "AI Models", str(exc))
            return
        QMessageBox.information(self, "AI Models", "Saved API key removed.")

    def _security(self) -> QWidget:
        c = section("Security", "Protect the workspace and sensitive documents.")
        c.body.addWidget(setting_row("Two-factor authentication", "Require an authenticator code at sign-in", Toggle(True)))
        c.body.addWidget(divider())
        c.body.addWidget(setting_row("Single sign-on", "Sign in with your company identity provider", Toggle(False)))
        c.body.addWidget(divider())
        c.body.addWidget(setting_row("Redact personal data before AI", "Mask ID numbers and bank details sent to models", Toggle(True)))
        c.body.addWidget(divider())
        c.body.addWidget(setting_row("Audit log", "Keep a record of every approval and edit", Toggle(True)))
        return page(c)

    def _notifications(self) -> QWidget:
        c = section("Notifications", "Choose what interrupts you.")
        for t, d, on in [("Failed executions", "Alert me when a workflow fails", True),
                         ("Approval requests", "Notify me when something needs a decision", True),
                         ("Weekly summary", "Monday digest of time saved and errors", False),
                         ("Product updates", "New integrations and features", False)]:
            c.body.addWidget(setting_row(t, d, Toggle(on)))
            c.body.addWidget(divider())
        return page(c)

    def _billing(self) -> QWidget:
        c = section("Plan", "Business · billed monthly")
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(13)
        bar.setTextVisible(False)
        c.body.addWidget(label("1,284 of 10,000 executions used this month", "muted"))
        c.body.addWidget(bar)
        row = QHBoxLayout()
        row.addWidget(IconButton("", "Manage billing"))
        row.addWidget(IconButton("sparkles", "Upgrade", "primary", 14))
        row.addStretch()
        c.body.addSpacing(8)
        c.body.addLayout(row)
        return page(c)
