import sys
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.services.filetypes import register_file_types
from app.services.workspace import BACKUP_EXTENSION, FLOW_EXTENSION
from app.ui.icons import app_icon
from app.ui.scale import clamp_scale
from app.ui.onboarding import OnboardingWindow
from app.ui.main_window import MainWindow
from app.ui.theme import stylesheet, theme


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("OfficeMind")
    app.setApplicationDisplayName("OfficeMind")
    app.setWindowIcon(app_icon())
    theme.text_pref = clamp_scale(QSettings("OfficeMind", "OfficeMindAI").value("text_size", 1.0))
    app.setStyleSheet(stylesheet(theme.t))
    register_file_types()          # .flow and .omb files get the OfficeMind icon (installed app only)

    onboarding = OnboardingWindow()
    dashboards: list[MainWindow] = []

    def open_dashboard(result: dict):
        workspace = result.get("workspace")
        dashboard = MainWindow(workspace)
        dashboard.set_organisation(workspace.name if workspace else result.get("name") or "")
        dashboard.workspace_switch_requested.connect(
            lambda restored, old=dashboard: switch_workspace(old, restored))
        dashboards.append(dashboard)
        dashboard.show()
        onboarding.hide()
        return dashboard

    def switch_workspace(old: MainWindow, restored):
        """A backup was restored from Settings: open it in a fresh window, then close this one."""
        old.pages["builder"].flush()
        open_dashboard({"workspace": restored})
        old.close()
        if old in dashboards:
            dashboards.remove(old)

    onboarding.completed.connect(open_dashboard)
    for argument in sys.argv[1:]:
        if Path(argument).suffix.lower() in (BACKUP_EXTENSION, FLOW_EXTENSION) and Path(argument).is_file():
            onboarding.pending_file = argument
            break
    onboarding.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
