"""Main window: collapsible sidebar, top bar, page stack."""
from PySide6.QtCore import QElapsedTimer, QPoint, QSettings, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence, QLinearGradient, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QMenu, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ..services.branding import load_workspace
from ..services.workspace import Workspace
from .icons import app_icon, icon
from .integration_hub import bind_workspace
from .ops_hub import bind_ops_workspace
from .pages.action_centre import ActionCentrePage
from .pages.agents import AgentsPage
from .pages.assistant import AssistantPage
from .pages.builder import BuilderPage
from .pages.dashboard import DashboardPage
from .pages.integration_tests import IntegrationTestPage
from .pages.library import LibraryPage
from .pages.marketplace import MarketplacePage
from .pages.runs import RunsPage
from .pages.settings import SettingsPage
from .pages.tools_page import ToolsPage
from .scheduler import Scheduler
from .theme import stylesheet, theme
from .widgets import Avatar, FadeStackedWidget, IconButton, LogoMark, NavButton, label

NAV = [
    ("WORKSPACE", [("dashboard", "Overview", "grid"),
                   ("builder", "Workflows", "workflow"),
                   ("library", "Library", "folder")]),
    ("AUTOMATION", [("logs", "Executions", "list"),
                    ("actions", "Action Centre", "check")]),
    ("CONNECT", [("marketplace", "Integrations", "plug"),
                  ("tests", "Test connections", "bolt"),
                  ("tools", "Tools", "code")]),
    ("AI STUDIO", [("assistant", "AI Assistant", "sparkles"),
                   ("agents", "AI Agents", "users")]),
]


EDGE_TOGGLE = 26     # width of the collapse button on the sidebar edge


def workspace_title(workspace: Workspace | None) -> str:
    return workspace.name if workspace else "No workspace"


class ProfileAvatar(Avatar):
    clicked = Signal()

    def __init__(self, initials: str, size: int = 32):
        super().__init__(initials, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Account options")
        self.setAccessibleName("Account options")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class NavGroupButton(QToolButton):
    def __init__(self, text: str):
        super().__init__()
        self.setObjectName("NavGroupButton")
        self.setText(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setArrowType(Qt.ArrowType.DownArrow)
        self.setCheckable(True)
        self.setChecked(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._sync_arrow)

    def _sync_arrow(self, expanded: bool):
        self.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)


class StartupLoader(QWidget):
    DURATION_MS = 900

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._elapsed_ms = 0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def start(self):
        self._elapsed_ms = 0
        self._clock.start()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._timer.start()

    def _advance(self):
        self._elapsed_ms = self._clock.elapsed()
        if self._elapsed_ms >= self.DURATION_MS:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def _placeholder(self, painter: QPainter, rect: QRectF, radius: float = 6):
        shine_width = 140
        shine_x = (self.width() + shine_width) * self._elapsed_ms / self.DURATION_MS - shine_width
        gradient = QLinearGradient(shine_x, 0, shine_x + shine_width, 0)
        gradient.setColorAt(0, QColor(theme["surface2"]))
        gradient.setColorAt(0.5, QColor(theme["surface3"]))
        gradient.setColorAt(1, QColor(theme["surface2"]))
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, radius, radius)
        painter.restore()

    def _card(self, painter: QPainter, rect: QRectF):
        painter.setPen(QPen(QColor(theme["border"]), 1))
        painter.setBrush(QColor(theme["surface"]))
        painter.drawRoundedRect(rect, 12, 12)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(theme["bg"]))
        width, height = self.width(), self.height()
        margin = 32

        painter.fillRect(QRectF(0, 0, width, 3), QColor(theme["surface3"]))
        progress = min(1.0, self._elapsed_ms / self.DURATION_MS)
        painter.fillRect(QRectF(0, 0, width * progress, 3), QColor(theme["accent"]))

        self._placeholder(painter, QRectF(margin, 36, min(220, width * 0.4), 22), 7)
        self._placeholder(painter, QRectF(margin, 68, min(340, width * 0.55), 12), 6)

        gap = 14
        card_width = max(80, (width - margin * 2 - gap * 2) / 3)
        cards_y = 108
        card_height = 104
        for index in range(3):
            x = margin + index * (card_width + gap)
            card = QRectF(x, cards_y, card_width, card_height)
            self._card(painter, card)
            self._placeholder(painter, QRectF(x + 16, cards_y + 20, card_width * 0.45, 11), 5)
            self._placeholder(painter, QRectF(x + 16, cards_y + 48, card_width * 0.58, 24), 6)

        content_y = cards_y + card_height + 18
        content_width = width - margin * 2
        left_width = (content_width - gap) * 0.64
        left = QRectF(margin, content_y, left_width, max(130, height - content_y - margin))
        right = QRectF(margin + left_width + gap, content_y, content_width - left_width - gap, left.height())
        for panel in (left, right):
            self._card(painter, panel)
            self._placeholder(painter, QRectF(panel.x() + 16, panel.y() + 18, panel.width() * 0.48, 12), 5)
        for index in range(5):
            line_y = left.y() + 54 + index * 25
            self._placeholder(painter, QRectF(left.x() + 16, line_y, left.width() * (0.82 if index % 2 else 0.65), 9), 4)
        for index in range(4):
            line_y = right.y() + 54 + index * 31
            self._placeholder(painter, QRectF(right.x() + 16, line_y, right.width() * (0.8 if index % 2 else 0.58), 10), 4)


class MainWindow(QMainWindow):
    workspace_switch_requested = Signal(object)    # a restored Workspace to open instead

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.workspace = workspace
        bind_workspace(workspace)       # integrations and database connections live in the workspace
        bind_ops_workspace(workspace)   # governed connectors and operations records
        self.setWindowTitle("OfficeMind")
        self.setWindowIcon(app_icon())
        self.resize(1440, 900)
        self.setMinimumSize(640, 480)
        self._collapsed = False
        self._sidebar_override: bool | None = None
        self._sidebar_mode = "main"
        self._current_main_page = "dashboard"
        self._previous_main_page = "dashboard"
        self._main_nav_scroll_value = 0
        self._settings_nav_scroll_value = 0
        self._settings = QSettings("OfficeMind", "OfficeMindAI")

        root = QWidget(objectName="Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        # One queue and its workers for the whole window: the Executions screen can
        # retry and stop what it shows, and environment variables reach a run.
        self.execution_manager = self._start_execution_manager(workspace)
        # The listeners: webhooks, the mailbox, database and folder watchers and the clock.
        self.automation = self._start_automation(workspace, self.execution_manager)
        self.pages: dict[str, QWidget] = {}
        self.stack = FadeStackedWidget()
        for key, build in [("dashboard", DashboardPage),
                           ("builder", lambda: BuilderPage(workspace)),
                           ("library", lambda: LibraryPage(workspace)),
                           ("assistant", lambda: AssistantPage(workspace)),
                           ("agents", lambda: AgentsPage(workspace=workspace)),
                           ("marketplace", MarketplacePage),
                           ("actions", ActionCentrePage),
                           ("tests", IntegrationTestPage),
                           ("tools", lambda: ToolsPage(workspace)),
                           ("logs", lambda: RunsPage(workspace, self.execution_manager,
                                                     getattr(self, "automation", None)))]:
            self.pages[key] = build()
            self.stack.addWidget(self.pages[key])
        self.pages["logs"].open_flow_requested.connect(self._open_workflow_by_id)
        self.pages["library"].open_workflow_requested.connect(self._open_workflow)
        self.pages["builder"].open_agents_requested.connect(lambda: self.go("agents"))
        self.pages["builder"].ai_build_requested.connect(self._build_workflow_with_ai)
        self.pages["assistant"].open_operations.connect(self._open_operation)
        self.pages["assistant"].flow_ready.connect(self._open_ai_flow)
        self.pages["assistant"].agents_requested.connect(lambda: self.go("agents"))
        self.pages["agents"].sync_org()
        self.pages["agents"].edit_workflows_requested.connect(self._edit_agent_workflow)
        if hasattr(self.pages["builder"], "set_automation"):
            self.pages["builder"].set_automation(self.automation)
        self.settings_page = SettingsPage(workspace)
        if hasattr(self.settings_page, "backup_page"):
            self.settings_page.backup_page.switch_workspace.connect(self.workspace_switch_requested)
        self.pages["settings"] = self.settings_page
        self.stack.addWidget(self.settings_page)

        h.addWidget(self._build_sidebar())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._build_topbar())
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)

        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self.toggle_sidebar)

        self._theme_dirty = False
        branding = load_workspace(self.workspace)
        theme.set_branding(branding if not branding.is_default else None)
        theme.changed.connect(self._on_theme)
        self._on_theme("dark")
        self.go("dashboard")
        self.scheduler = Scheduler(workspace, parent=self)
        self.scheduler.ticked.connect(self._on_scheduled)
        self.scheduler.start()
        self.loading_overlay = StartupLoader(self.stack)
        QTimer.singleShot(0, self.loading_overlay.start)

    def _on_scheduled(self, result: dict) -> None:
        """Show what the clock did: the runs it started and the approvals it applied."""
        builder = self.pages.get("builder")
        if builder is None:
            return
        for item in result.get("ran") or []:
            builder.log(f"Scheduled: {item.get('flow', 'Workflow')} · {item.get('status', '')}")
        for note in result.get("notes") or []:
            builder.log(note)
        for error in result.get("errors") or []:
            builder.log(f"Schedule problem: {error}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "nav_buttons"):
            if self.width() < 900:
                collapsed = True
            elif self._sidebar_override is None:
                collapsed = self.width() < 1180
            else:
                collapsed = self._sidebar_override
            self._set_sidebar_collapsed(collapsed)
        overlay = getattr(self, "loading_overlay", None)
        if overlay and overlay.isVisible():
            overlay.setGeometry(self.stack.rect())
        if hasattr(self, "search"):
            self.search.setFixedWidth(max(120, min(400, self.width() - 800)))
        if hasattr(self, "ask_btn"):
            self.ask_btn.setText("" if self.width() < 900 else "Ask AI")
            self.ask_btn.setToolTip("Ask AI" if self.width() < 900 else "")
        self._place_collapse_button()
        theme.set_window_width(self.width())   # re-styles only when a breakpoint is crossed

    # ------------------------------------------------------------ sidebar
    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame(objectName="Sidebar")
        self.sidebar.setFixedWidth(self._sidebar_width(False))
        col = QVBoxLayout(self.sidebar)
        col.setContentsMargins(14, 16, 14, 14)
        col.setSpacing(8)

        brand = QHBoxLayout()
        self.brand_layout = brand
        brand.setSpacing(8)
        brand.setContentsMargins(4, 0, 0, 4)
        self.logo_mark = LogoMark(34)
        brand.addWidget(self.logo_mark)
        self.brand_text = label("OfficeMind", "brand")
        brand.addWidget(self.brand_text)
        col.addLayout(brand)
        self.settings_back_button = NavButton("chevron-left", "Back to main menu")
        self.settings_back_button.setCheckable(False)
        self.settings_back_button.clicked.connect(self._back_from_settings)
        self.settings_back_button.hide()
        col.addWidget(self.settings_back_button)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.nav_buttons = {}
        self.captions: list[NavGroupButton] = []
        self.nav_groups: dict[str, QWidget] = {}
        self.nav_group_layouts: list[QVBoxLayout] = []
        self.nav_scroll = QScrollArea()
        self.nav_scroll.setWidgetResizable(True)
        self.nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        nav_content = QWidget()
        nav_layout = QVBoxLayout(nav_content)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(6)

        for caption, items in NAV:
            cap = NavGroupButton(caption)
            self.captions.append(cap)
            nav_layout.addWidget(cap)
            group_content = QWidget()
            group_layout = QVBoxLayout(group_content)
            group_layout.setContentsMargins(12, 0, 0, 0)
            group_layout.setSpacing(3)
            self.nav_group_layouts.append(group_layout)
            for key, text, ic in items:
                self._add_nav(group_layout, key, text, ic)
            nav_layout.addWidget(group_content)
            self.nav_groups[caption] = group_content
            cap.toggled.connect(
                lambda expanded, content=group_content:
                content.setVisible(expanded))
        nav_layout.addStretch()
        self.nav_scroll.setWidget(nav_content)
        self.main_nav_widget = nav_content
        col.addWidget(self.nav_scroll, 1)

        self.brand_gap = QWidget()
        self.brand_gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        brand.addWidget(self.brand_gap)
        # The collapse button sits on the sidebar edge, not inside it, so the
        # logo stays clear when the sidebar is collapsed.
        self.collapse_btn = IconButton(
            "panel-left", "", "icon", 16, "Collapse sidebar (Ctrl+B)")
        self.collapse_btn.setObjectName("EdgeToggle")
        self.collapse_btn.setFixedSize(EDGE_TOGGLE, EDGE_TOGGLE)
        self.collapse_btn.clicked.connect(self.toggle_sidebar)
        self.collapse_btn.setParent(self.centralWidget())
        self.collapse_btn.raise_()

        self.sidebar_separator = QFrame(objectName="Divider")
        self.sidebar_separator.setFixedHeight(1)
        col.addWidget(self.sidebar_separator)
        self.settings_nav_button = self._add_nav(col, "settings", "Settings", "gear")
        return self.sidebar

    def _add_nav(self, layout, key, text, ic):
        b = NavButton(ic, text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False, k=key: self.go(k))
        self.group.addButton(b)
        self.nav_buttons[key] = b
        layout.addWidget(b)
        return b

    @staticmethod
    def _sidebar_width(collapsed: bool) -> int:
        """Wide enough for the labels at the current text size, never huge."""
        return 72 if collapsed else max(220, min(300, theme.px(240)))

    def toggle_sidebar(self):
        self._sidebar_override = not self._collapsed
        self._set_sidebar_collapsed(self._sidebar_override)

    def _set_sidebar_collapsed(self, collapsed: bool):
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        c = collapsed
        self.sidebar.setFixedWidth(self._sidebar_width(c))
        self.sidebar.layout().setContentsMargins(8 if c else 14, 16, 8 if c else 14, 14)
        self.brand_layout.setSpacing(0 if c else 8)
        for b in self.nav_buttons.values():
            b.set_collapsed(c)
        self.settings_back_button.set_collapsed(c)
        self.logo_mark.setFixedSize(24 if c else 34, 24 if c else 34)
        self.logo_mark.setVisible(True)
        self.brand_text.setVisible(not c)
        # Collapsed: centre the logo in the narrow bar and hide the gap.
        self.brand_layout.setContentsMargins(0, 0, 0, 4)
        self.brand_gap.setVisible(not c)
        self.brand_layout.setAlignment(
            Qt.AlignmentFlag.AlignHCenter if c else Qt.AlignmentFlag.AlignLeft)
        for w in self.captions:
            w.setVisible(not c)
        for layout in self.nav_group_layouts:
            layout.setContentsMargins(0 if c else 12, 0, 0, 0)
        self.settings_page.set_navigation_collapsed(c)
        self.collapse_btn.setToolTip(
            "Expand sidebar (Ctrl+B)" if c else "Collapse sidebar (Ctrl+B)")
        self._place_collapse_button()

    def _place_collapse_button(self) -> None:
        """Centre the edge button on the sidebar's right edge, half over it."""
        button = getattr(self, "collapse_btn", None)
        sidebar = getattr(self, "sidebar", None)
        if button is None or sidebar is None:
            return
        size = button.width()
        y = 16 + (self.logo_mark.height() - size) // 2
        button.move(sidebar.geometry().right() + 1 - size // 2, y)
        button.raise_()

    # ------------------------------------------------------------ top bar
    def _build_topbar(self) -> QFrame:
        bar = QFrame(objectName="TopBar")
        self.topbar = bar
        bar.setFixedHeight(theme.px(60, 52))
        row = QHBoxLayout(bar)
        row.setContentsMargins(24, 0, 20, 0)
        row.setSpacing(10)
        self.crumb = label("Overview", "h2")
        row.addWidget(self.crumb)
        row.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search workflows, apps, documents…   Ctrl+K")
        self.search.setMinimumWidth(120)
        self.search.setMaximumWidth(400)
        self.search_action = self.search.addAction(icon("search", theme["text3"], 16),
                                                   QLineEdit.ActionPosition.LeadingPosition)
        row.addWidget(self.search)
        row.addStretch()
        self.ask_btn = IconButton("sparkles", "Ask AI", "ghost", 16)
        self.ask_btn.clicked.connect(lambda: self.go("assistant"))
        row.addWidget(self.ask_btn)
        bell = IconButton("bell", "", "icon", 18, "Notifications")
        bell.setFixedSize(36, 36)
        row.addWidget(bell)
        self.profile_avatar = ProfileAvatar("AM", 32)
        self.profile_avatar.clicked.connect(self._show_profile_menu)
        row.addWidget(self.profile_avatar)
        self.profile_menu = QMenu(self)
        account_action = QAction(workspace_title(self.workspace), self.profile_menu)
        account_action.setEnabled(False)
        self.profile_menu.addAction(account_action)
        self.profile_menu.addSeparator()
        self.logout_action = QAction(
            icon("logout", theme["err"], 16), "Log out", self.profile_menu)
        self.logout_action.triggered.connect(self._logout)
        self.profile_menu.addAction(self.logout_action)
        return bar

    def _show_profile_menu(self):
        self.profile_menu.popup(
            self.profile_avatar.mapToGlobal(QPoint(0, self.profile_avatar.height())))

    def _logout(self):
        self.close()

    def closeEvent(self, event):
        """Save the open workflow and let a running backup finish before closing."""
        try:
            theme.changed.disconnect(self._on_theme)
        except (RuntimeError, TypeError):
            pass
        scheduler = getattr(self, "scheduler", None)
        if scheduler is not None:
            scheduler.stop()
        automation = getattr(self, "automation", None)
        if automation is not None:
            try:
                automation.stop()
            except Exception:                 # a stopped service must not block the close
                pass
        manager = getattr(self, "execution_manager", None)
        if manager is not None:
            try:
                manager.close()
            except Exception:                 # a closed database must not block the close
                pass
        builder = self.pages.get("builder")
        if builder is not None:
            builder.flush()
        backup = getattr(self.settings_page, "backup_page", None)
        if backup is not None:
            backup.shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------ behaviour
    def set_organisation(self, name: str):
        """Show the organisation's name in the title bar and the workflow breadcrumb."""
        if name:
            self.setWindowTitle(f"OfficeMind - {name}")
        self.pages["builder"].set_organisation(name)

    def _build_workflow_with_ai(self):
        """The builder's Build with AI button: use the AI Assistant tab, not a new window."""
        self.go("assistant")
        self.pages["assistant"].start_workflow_build()

    def _open_ai_flow(self, flow):
        """Save the AI-made workflow and show it on the builder canvas."""
        self.pages["builder"].open_ai_flow(flow)
        self.go("builder")

    @staticmethod
    def _running_service(workspace):
        """The OfficeMind Service of this project, or None when it is not running."""
        try:
            from ..services.service_api import running_service

            return running_service(workspace)
        except Exception:                 # noqa: BLE001 - the window still works alone
            return None

    @staticmethod
    def _start_execution_manager(workspace):
        """Start the queue, or return None when the workspace cannot hold it."""
        if workspace is None:
            return None
        if MainWindow._running_service(workspace) is not None:
            return None                   # the service owns the queue: one writer

        try:
            from ..automation.platform import Environment
            from ..automation.runtime import ExecutionManager
            return ExecutionManager(workspace, workers=2,
                                    environment=Environment(workspace).run_values).start()
        except Exception:                     # noqa: BLE001 - the editor still works
            return None

    @staticmethod
    def _start_automation(workspace, manager):
        """Start the trigger listeners beside the editor, or return None."""
        if workspace is None:
            return None
        if MainWindow._running_service(workspace) is not None:
            return None                   # the service listens: do not answer twice

        try:
            from ..automation.listeners import AutomationService
            return AutomationService(workspace, manager).start()
        except Exception:                     # noqa: BLE001 - the editor still works
            return None

    def _open_workflow(self, stem: str) -> None:
        self.go("builder")
        self.pages["builder"].open_workflow(stem)

    def _open_workflow_by_id(self, flow_id: str) -> None:
        builder = self.pages.get("builder")
        if builder is None or builder.library is None:
            return
        for flow in builder.library.summaries():
            if flow.get("id") == flow_id:
                self._open_workflow(flow["stem"])
                return

    def _open_operation(self, proposal_id: str):
        self.go("actions")
        page = self.pages["actions"]
        if proposal_id:
            page.select(proposal_id)
        else:
            page.refresh()

    def _edit_agent_workflow(self, agent_id: str):
        self.go("builder")
        self.pages["builder"].open_for_agent(agent_id)

    def go(self, key: str):
        if key == "settings":
            if self._sidebar_mode != "settings":
                self._previous_main_page = self._current_main_page
                self._show_settings_sidebar()
        else:
            if self._sidebar_mode == "settings":
                self._show_main_sidebar()
            self._current_main_page = key
        self.stack.setCurrentWidget(self.pages[key])
        if key in self.nav_buttons:
            self.nav_buttons[key].setChecked(True)
        titles = {k: t for _, items in NAV for k, t, _ in items}
        titles["settings"] = "Settings"
        self.crumb.setText(titles[key])
        if key == "builder":
            self.pages["agents"].sync_org()
            self.pages["builder"].list_view.refresh()
            self.pages["builder"].view.fit_graph()

    def _show_settings_sidebar(self):
        self._main_nav_scroll_value = self.nav_scroll.verticalScrollBar().value()
        self.nav_scroll.takeWidget()
        self.nav_scroll.setWidget(self.settings_page.navigation)
        self.nav_scroll.verticalScrollBar().setValue(self._settings_nav_scroll_value)
        self._sidebar_mode = "settings"
        self.sidebar_separator.hide()
        self.settings_nav_button.hide()
        self.settings_back_button.show()
        self.settings_page.set_navigation_collapsed(self._collapsed)

    def _show_main_sidebar(self):
        self._settings_nav_scroll_value = self.nav_scroll.verticalScrollBar().value()
        self.nav_scroll.takeWidget()
        self.nav_scroll.setWidget(self.main_nav_widget)
        self.nav_scroll.verticalScrollBar().setValue(self._main_nav_scroll_value)
        self._sidebar_mode = "main"
        self.sidebar_separator.show()
        self.settings_nav_button.show()
        self.settings_back_button.hide()
        self.logo_mark.setVisible(True)     # always clear, the edge button is outside
        self.brand_text.setVisible(not self._collapsed)
        for caption in self.captions:
            caption.setVisible(not self._collapsed)

    def _back_from_settings(self):
        if self._sidebar_mode != "settings":
            return
        previous_page = self._previous_main_page
        self._show_main_sidebar()
        self.go(previous_page)

    def showEvent(self, event):
        super().showEvent(event)
        if self._theme_dirty:
            QTimer.singleShot(0, lambda: self._on_theme("dark"))

    def _on_theme(self, name: str):
        # Windows that are hidden (closed ones from an earlier project) only mark
        # themselves. Styling them now would restyle every widget on each change.
        if not self.isVisible():
            self._theme_dirty = True
            return
        self._theme_dirty = False
        QApplication.instance().setStyleSheet(stylesheet(theme.t))
        organisation = theme.branding.organisation if theme.branding is not None else ""
        self.brand_text.setText(organisation or "OfficeMind")
        if organisation:
            self.setWindowTitle(f"{organisation} - OfficeMind")
        self.topbar.setFixedHeight(theme.px(60, 52))
        self.sidebar.setFixedWidth(self._sidebar_width(self._collapsed))
        self._place_collapse_button()
        self.search_action.setIcon(icon("search", theme["text3"], 16))
        self.logout_action.setIcon(icon("logout", theme["err"], 16))
        for w in self.findChildren(QWidget):
            fn = getattr(w, "refresh_theme", None)
            if callable(fn):
                fn()
            w.update()
