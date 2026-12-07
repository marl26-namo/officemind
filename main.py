import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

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

    onboarding = OnboardingWindow()
    dashboard_windows = []

    def open_dashboard(workspace: dict):
        dashboard = MainWindow()
        workspace_name = workspace.get("name")
        if workspace_name:
            dashboard.setWindowTitle(f"OfficeMind - {workspace_name}")
        dashboard_windows.append(dashboard)
        dashboard.show()
        onboarding.hide()

    onboarding.completed.connect(open_dashboard)
    onboarding.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
