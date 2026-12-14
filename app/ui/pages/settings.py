"""Settings: branding, appearance, profile, security, notifications, billing."""
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
    QVBoxLayout, QWidget,
)

from ...services.branding import (
    BRANDING_EXTENSION, Branding, BrandingError, COLOR_GROUPS,
    load_workspace, palette_from_color, save_workspace, set_logo,
)
from ...services.credentials import delete_provider_key, save_provider_key
from ...data.integrations import CATALOG
from ..icons import node_pixmap
from .approvals import ApprovalsPage
from .documents import DocumentsPage
from .backup import BackupPage
from ..scale import TEXT_SIZES
from ..theme import DEFAULT, theme
from ..responsive import PageMargins
from ..widgets import (
    Avatar, Badge, Card, FadeStackedWidget, IconButton, NavButton, PageHeader,
    Toggle, divider,
    label, scrolled,
)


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
    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        PageMargins(self, root)
        root.setSpacing(18)
        root.addWidget(PageHeader(
            "Settings & workspace",
            "Manage preferences, workspace, documents, and approvals.",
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
        # The workspace first, as in Activepieces: the look, the connections and the
        # data, then the person's own preferences.
        sections = [
            ("WORKSPACE", [
                ("branding", "Branding and Colours", "sparkles", self._branding),
                ("connections", "Connections", "link", self._connections),
                ("approvals", "Approvals", "check", lambda: ApprovalsPage(self.workspace)),
                ("documents", "Documents", "file", DocumentsPage),
                ("backup", "Workspace & Backup", "archive", self._backup_page),
                ("channels", "Channels", "mail", self._channels),
            ]),
            ("PREFERENCES", [
                ("appearance", "Appearance", "palette", self._appearance),
                ("profile", "Profile", "user", self._profile),
                ("security", "Security", "shield", self._security),
                ("notifications", "Notifications", "bell", self._notifications),
                ("billing", "Billing", "card", self._billing),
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
        self.stack.setCurrentIndex(list(self.nav_buttons).index("appearance"))

    def _backup_page(self) -> QWidget:
        self.backup_page = BackupPage(self.workspace)
        return self.backup_page

    def _branding(self) -> QWidget:
        self.branding_page = BrandingPage(self.workspace)
        return self.branding_page

    def _channels(self) -> QWidget:
        self.channels_page = ChannelsPage(self.workspace)
        return self.channels_page

    def set_navigation_collapsed(self, collapsed: bool):
        for button in self.nav_buttons.values():
            button.set_collapsed(collapsed)
        for caption in self.navigation_captions:
            caption.setVisible(not collapsed)

    # --- pages ---------------------------------------------------------------
    def _appearance(self) -> QWidget:
        d = section("Display", "Choose how OfficeMind AI looks.")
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
        return page(d)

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
        for name, val in [("Full name", ""), ("Email", ""), ("Role", "")]:
            c.body.addWidget(label(name, "caption"))
            e = QLineEdit(val)
            c.body.addWidget(e)
        return page(c)

    def _connections(self) -> QWidget:
        c = section("Connected accounts", "Credentials are stored encrypted and never shown to the AI.")
        for it in [i for i in CATALOG.values() if i.dynamic]:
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
            col.addWidget(label(it.kind or "Custom integration", "caption"))
            r.addLayout(col, 1)
            r.addWidget(Badge("Connected", "ok"))
            r.addWidget(IconButton("dots", "", "icon", 16))
            host = QWidget()
            host.setLayout(r)
            c.body.addWidget(host)
        return page(c)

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


class ChannelsPage(QWidget):
    """Email (SMTP / IMAP) and WhatsApp settings, moved here from the AI Agents page.

    One mailbox sets up sending and receiving together. A ready mailbox becomes a
    workflow node named after the mail service (for example Gmail), and a ready
    WhatsApp number becomes a WhatsApp node.
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        card = section(
            "Channels",
            "One mailbox sends and receives mail for the agents. WhatsApp sends and "
            "receives messages. Passwords and tokens are kept in this project, encrypted.")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        card.body.addLayout(self.rows)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        open_button = IconButton("settings", "Open channel settings", "primary", 14)
        open_button.clicked.connect(self._open)
        refresh = IconButton("bolt", "Refresh status", "outline", 14)
        refresh.clicked.connect(self._refresh)
        buttons.addWidget(open_button)
        buttons.addWidget(refresh)
        buttons.addStretch()
        card.body.addLayout(buttons)
        tests = QHBoxLayout()
        tests.setSpacing(8)
        test_email = IconButton("mail", "Send test email", "outline", 14)
        test_email.clicked.connect(self._test_email)
        test_message = IconButton("bell", "Send test WhatsApp message", "outline", 14)
        test_message.clicked.connect(self._test_message)
        tests.addWidget(test_email)
        tests.addWidget(test_message)
        tests.addStretch()
        card.body.addLayout(tests)
        self.test_status = label(
            "The tests use the saved settings. Save the settings first, then test.",
            "caption", True)
        card.body.addWidget(self.test_status)
        note = label(
            "After you save a complete mailbox, a node named after the mail service "
            "(for example Gmail) appears in the workflow node list. A ready WhatsApp number "
            "adds a WhatsApp node. Endpoints that still need your details open on the "
            "canvas when the AI builds a workflow.", "caption", True)
        card.body.addWidget(note)
        outer.addWidget(page(card))
        self._refresh()

    def _store(self):
        from ...agents.store import OrgStore
        if self.workspace is not None:
            return OrgStore(Path(self.workspace.folder("agents")) / "agents.db")
        from .agents import default_store_path
        return OrgStore(default_store_path())

    def _refresh(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.cfg = None
        try:
            from ...agents import channels
            store = self._store()
            try:
                cfg = channels.ChannelConfig.load(store, workspace=self.workspace)
            finally:
                store.close()
        except Exception as exc:            # a project with no staff file yet
            self.rows.addWidget(label(f"Channel settings could not be read: {exc}", "caption", True))
            return
        self.cfg = cfg
        service = cfg.mail_provider or "No mail service chosen"
        for title, on, detail in (
                ("Email out (SMTP)", cfg.can_send_email, cfg.smtp_host or "not set"),
                ("Email in (IMAP)", cfg.can_receive_email, cfg.imap_host or "not set"),
                ("WhatsApp", cfg.can_use_whatsapp, cfg.whatsapp_phone_id or "not set"),
                ("Custom messaging", cfg.can_use_custom_messaging, "chosen on the Integrations page")):
            r = QHBoxLayout()
            r.addWidget(label(title, "h3"), 1)
            r.addWidget(label(detail, "caption", True))
            r.addWidget(Badge("On" if on else "Not set", "ok" if on else "neutral"))
            holder = QWidget()
            holder.setLayout(r)
            self.rows.addWidget(holder)
        self.rows.addWidget(label(f"Mail service: {service}", "caption", True))
        problems = cfg.mail_problems()
        if problems:
            self.rows.addWidget(label("Mail is not ready: " + " ".join(problems), "caption", True))

    def _open(self) -> None:
        from .agents_dialogs import ChannelsDialog
        store = self._store()
        try:
            ChannelsDialog(store, self, workspace=self.workspace).exec()
        finally:
            store.close()
        self._refresh()

    # -- tests ---------------------------------------------------------------
    def _test_email(self) -> None:
        cfg = getattr(self, "cfg", None)
        if cfg is None:
            self.test_status.setText("Save the channel settings first, then test.")
            return
        default = cfg.mail_from or cfg.smtp_user or cfg.imap_user
        address, ok = QInputDialog.getText(
            self, "Send test email", "Send the test email to (for example your own Gmail address):",
            QLineEdit.EchoMode.Normal, default)
        if not ok or not address.strip():
            return
        self._run_test("mail", cfg, address.strip())

    def _test_message(self) -> None:
        cfg = getattr(self, "cfg", None)
        if cfg is None:
            self.test_status.setText("Save the channel settings first, then test.")
            return
        address, ok = QInputDialog.getText(
            self, "Send test message", "Send the test message to this phone number "
            "(with the country code, for example 265991234567):",
            QLineEdit.EchoMode.Normal, "")
        if not ok or not address.strip():
            return
        self._run_test("message", cfg, address.strip())

    def _run_test(self, kind: str, cfg, address: str) -> None:
        self.test_status.setText("Testing…")
        self.test_worker = ChannelTestWorker(kind, cfg, address, self)
        self.test_worker.done.connect(self._test_done)
        self.test_worker.start()

    def _test_done(self, result: dict) -> None:
        lines = list(result.get("lines") or [])
        self.test_status.setText(" ".join(lines))
        title = "Test worked" if result.get("ok") else "Test did not work"
        if result.get("ok"):
            QMessageBox.information(self, title, "\n".join(lines))
        else:
            QMessageBox.warning(self, title, "\n".join(lines))


class ChannelTestWorker(QThread):
    """Runs a mail or message test off the window, so the app never freezes."""

    done = Signal(dict)

    def __init__(self, kind: str, cfg, address: str, parent=None):
        super().__init__(parent)
        self.kind, self.cfg, self.address = kind, cfg, address

    def run(self) -> None:
        from ...agents import channels
        try:
            result = (channels.test_mail(self.cfg, self.address) if self.kind == "mail"
                      else channels.test_message(self.cfg, self.address))
        except Exception as exc:            # noqa: BLE001 - shown in the Settings page
            result = {"ok": False, "lines": [f"The test failed: {exc}"]}
        self.done.emit(result)


COLOR_LABELS = {
    "bg": "App window", "sidebar": "Side bar", "surface": "Panels and cards",
    "surface2": "Fields and buttons", "surface3": "Hover and raised areas",
    "border": "Borders", "border_strong": "Strong borders",
    "text": "Main text", "text2": "Second text", "text3": "Faint text",
    "accent": "Accent", "accent_hover": "Accent (hover)", "accent_soft": "Accent (soft)",
    "ok": "Success", "warn": "Warning", "err": "Error", "info": "Info",
    "violet": "Violet", "canvas": "Canvas", "grid": "Grid lines",
    "node": "Canvas nodes", "port": "Ports", "edge": "Edges",
}


class ColorField(QWidget):
    """One colour: a swatch that opens the colour picker and its hex value."""

    changed = Signal()

    def __init__(self, value: str):
        super().__init__()
        self.value = value
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.button = QPushButton(objectName="Swatch")
        self.button.setFixedSize(26, 26)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip("Choose a colour")
        self.button.clicked.connect(self._pick)
        self.edit = QLineEdit(value)
        self.edit.setFixedWidth(88)
        self.edit.setMaxLength(7)
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.editingFinished.connect(self._typed)
        line.addWidget(self.button)
        line.addWidget(self.edit)
        self._paint()

    def _paint(self) -> None:
        self.button.setStyleSheet(
            f"QPushButton#Swatch {{ background: {self.value}; border: 1px solid "
            f"rgba(128, 128, 140, 0.55); border-radius: 7px; }}")

    def set_value(self, value: str, notify: bool = False) -> None:
        self.value = value
        self.edit.setText(value)
        self._paint()
        if notify:
            self.changed.emit()

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.value), self, "Choose a colour")
        if chosen.isValid():
            self.set_value(chosen.name(), notify=True)

    def _typed(self) -> None:
        text = self.edit.text().strip()
        if len(text) == 7 and text.startswith("#"):
            try:
                int(text[1:], 16)
            except ValueError:
                pass
            else:
                self.set_value(text.lower(), notify=True)
                return
        self.edit.setText(self.value)


class BrandingPage(QWidget):
    """Organisation name, logo and every colour, saved as one .ofms file."""

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        self.branding = load_workspace(workspace)
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        identity = section(
            "Organisation brand",
            "Your company name and logo appear in the app and in the title bar.")
        self.name_edit = QLineEdit(self.branding.organisation)
        self.name_edit.setPlaceholderText("e.g. Acme Group")
        self.name_edit.editingFinished.connect(self._name_changed)
        identity.body.addWidget(setting_row(
            "Organisation name", "Shown next to the logo and in the title bar",
            self.name_edit))
        identity.body.addWidget(divider())

        logo_box = QHBoxLayout()
        logo_box.setSpacing(14)
        self.logo_preview = QLabel()
        self.logo_preview.setFixedSize(56, 56)
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setStyleSheet(
            "border: 1px solid rgba(128, 128, 140, 0.35); border-radius: 12px;")
        logo_box.addWidget(self.logo_preview)
        logo_text = QVBoxLayout()
        logo_text.setSpacing(6)
        logo_text.addWidget(label("Logo", "h3"))
        logo_text.addWidget(label("PNG, JPEG or WebP, up to 2 MB. A square image looks best.",
                                  "caption", True))
        buttons = QHBoxLayout()
        choose = IconButton("", "Choose logo", "outline", 13)
        choose.clicked.connect(self._choose_logo)
        remove = IconButton("", "Remove", "ghost", 13)
        remove.clicked.connect(self._remove_logo)
        buttons.addWidget(choose)
        buttons.addWidget(remove)
        buttons.addStretch()
        logo_text.addLayout(buttons)
        logo_box.addLayout(logo_text, 1)
        identity.body.addLayout(logo_box)

        colours = section(
            "Interface colours",
            "Every colour in the app. Each change applies at once.")
        self.company_field = ColorField(self.branding.brand_color or DEFAULT["accent"])
        self.company_field.changed.connect(self._company_changed)
        colours.body.addWidget(setting_row(
            "Company colour",
            "Pick one colour. OfficeMind makes the whole palette from it. "
            "This replaces the colours below; you can change any of them after.",
            self.company_field))
        colours.body.addWidget(divider())
        base = DEFAULT
        saved = self.branding.clean_colors()
        self.fields: dict[str, ColorField] = {}
        for title, tokens in COLOR_GROUPS:
            colours.body.addWidget(label(title, "h3"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(22)
            grid.setVerticalSpacing(2)
            for index, token in enumerate(tokens):
                field = ColorField(saved.get(token, base[token]))
                field.changed.connect(self._color_changed)
                self.fields[token] = field
                row = QWidget()
                line = QHBoxLayout(row)
                line.setContentsMargins(0, 4, 0, 4)
                line.setSpacing(8)
                line.addWidget(label(COLOR_LABELS.get(token, token), "muted"))
                line.addStretch()
                line.addWidget(field)
                grid.addWidget(row, index // 2, index % 2)
            colours.body.addLayout(grid)
            colours.body.addSpacing(8)

        files = section(
            "Settings file",
            "One .ofms file holds this branding. It lives in the project's settings "
            "folder, so every backup also backs it up.")
        self.file_path = label("", "caption", True)
        files.body.addWidget(self.file_path)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        save = IconButton("", "Save now", "outline", 13)
        save.clicked.connect(self._save)
        export = IconButton("", "Export .ofms", "outline", 13)
        export.clicked.connect(self._export)
        import_ = IconButton("", "Import .ofms", "outline", 13)
        import_.clicked.connect(self._import)
        reset = IconButton("", "Reset to OfficeMind", "ghost", 13)
        reset.clicked.connect(self._reset)
        for button in (save, export, import_, reset):
            buttons.addWidget(button)
        buttons.addStretch()
        files.body.addLayout(buttons)
        self.status = label("", "caption", True)
        files.body.addWidget(self.status)

        outer.addWidget(page(identity, colours, files))

        self._refresh_logo()
        self._refresh_file()

    # -- ui state --------------------------------------------------------------
    def _refresh_logo(self) -> None:
        if not self.branding.logo:
            self.logo_preview.setPixmap(QPixmap())
            self.logo_preview.setText("None")
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(self.branding.logo):
            self.logo_preview.setText("")
            self.logo_preview.setPixmap(pixmap.scaled(
                48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        else:
            self.logo_preview.setText("None")

    def _refresh_file(self) -> None:
        if self.workspace is None:
            self.file_path.setText("Open a project to keep these settings in one .ofms file.")
        else:
            self.file_path.setText(str(Path(self.workspace.path) / "settings" / "branding.ofms"))

    def _load_into_ui(self) -> None:
        self._loading = True
        self.name_edit.setText(self.branding.organisation)
        base = DEFAULT
        saved = self.branding.clean_colors()
        self.company_field.set_value(self.branding.brand_color or saved.get("accent", base["accent"]))
        for token, field in self.fields.items():
            field.set_value(saved.get(token, base[token]))
        self._loading = False
        self._refresh_logo()

    # -- actions ---------------------------------------------------------------
    def _apply(self) -> None:
        if self._loading:
            return
        theme.set_branding(self.branding)
        self._save()

    def _name_changed(self) -> None:
        self.branding.organisation = self.name_edit.text().strip()[:120]
        self._apply()

    def _color_changed(self) -> None:
        self.branding.colors = {token: field.value for token, field in self.fields.items()}
        self._apply()

    def _company_changed(self) -> None:
        """One company colour fills every field, then applies and saves."""
        if self._loading:
            return
        value = self.company_field.value
        try:
            colors = palette_from_color(value)
        except BrandingError:
            self.company_field.set_value(self.branding.brand_color or DEFAULT["accent"])
            return
        self.branding.brand_color = value
        self.branding.colors = colors
        self._loading = True
        for token, field in self.fields.items():
            field.set_value(colors[token])
        self._loading = False
        self._apply()

    def _save(self) -> None:
        if self._loading:
            return
        if self.workspace is None:
            self.status.setText("Open a project to save these settings.")
            return
        try:
            path = save_workspace(self.workspace, self.branding)
        except BrandingError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText(f"Saved to {path}")

    def _choose_logo(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Choose your logo", str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp)")
        if not chosen:
            return
        try:
            data = Path(chosen).read_bytes()
        except OSError as exc:
            QMessageBox.warning(self, "Logo not changed",
                                f"The file could not be read: {exc}")
            return
        try:
            set_logo(self.branding, data, chosen)
        except BrandingError as exc:
            QMessageBox.warning(self, "Logo not changed", str(exc))
            return
        self._refresh_logo()
        self._apply()

    def _remove_logo(self) -> None:
        self.branding.logo = b""
        self.branding.logo_name = ""
        self._refresh_logo()
        self._apply()

    def _export(self) -> None:
        name = (self.branding.organisation or "officemind").replace(" ", "-").lower()
        target, _ = QFileDialog.getSaveFileName(
            self, "Export settings", str(Path.home() / f"{name}{BRANDING_EXTENSION}"),
            f"OfficeMind settings (*{BRANDING_EXTENSION})")
        if not target:
            return
        try:
            path = self.branding.save(target)
        except BrandingError as exc:
            QMessageBox.warning(self, "Settings not exported", str(exc))
            return
        self.status.setText(f"Exported to {path}")

    def _import(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Import settings", str(Path.home()),
            f"OfficeMind settings (*{BRANDING_EXTENSION})")
        if not chosen:
            return
        try:
            self.branding = Branding.load(chosen)
        except BrandingError as exc:
            QMessageBox.warning(self, "Settings not imported", str(exc))
            return
        self._load_into_ui()
        theme.set_branding(self.branding)
        self._save()
        self.status.setText(f"Imported {Path(chosen).name}")

    def _reset(self) -> None:
        self.branding = Branding()
        self.company_field.set_value(DEFAULT["accent"])
        self._load_into_ui()
        theme.set_branding(self.branding)
        self._save()
        self.status.setText("Back to the OfficeMind default look.")
