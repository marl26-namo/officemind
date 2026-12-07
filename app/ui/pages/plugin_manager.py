"""Local plugin installation, consent, lifecycle, and JSON action runner."""
import json
from pathlib import Path

from PySide6.QtCore import QThread, QStandardPaths, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
    QMessageBox, QVBoxLayout, QWidget,
)

from ...services.packages import PackageError, PackageManager, load_trusted_signers
from ...services.plugins import PluginError, PluginRegistry
from ..responsive import PageMargins
from ..widgets import Badge, Card, IconButton, PageHeader, label, scrolled


class PluginActionWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, registry: PluginRegistry, plugin_id: str,
                 action: str, payload: dict):
        super().__init__()
        self.registry = registry
        self.plugin_id = plugin_id
        self.action = action
        self.payload = payload

    def run(self):
        try:
            response = self.registry.invoke(self.plugin_id, self.action, self.payload)
            self.succeeded.emit(json.dumps(response, indent=2))
        except PluginError as exc:
            self.failed.emit(str(exc))


class PluginManagerPage(QWidget):
    def __init__(self):
        super().__init__()
        app_data = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation)
        self.trusted_signers = {}
        self.trust_store_error = None
        try:
            self.trusted_signers = load_trusted_signers(
                Path(app_data) / "trusted_publishers.json")
        except PackageError as exc:
            self.trust_store_error = str(exc)
        self.packages = PackageManager(trusted_signers=self.trusted_signers)
        self.registry = PluginRegistry(
            Path(app_data) / "plugins", self.trusted_signers)
        self._action_worker: PluginActionWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        PageMargins(self, root)
        root.setSpacing(16)
        header = PageHeader("Plugins",
                            "Install, enable and manage plugin packages for online services and connected apps, including Google ecosystem tools.")
        add_button = IconButton("plus", "Install / update", "primary", 14)
        add_button.clicked.connect(self._install)
        header.add_action(add_button)
        root.addWidget(header)

        notice = Card(14, 4)
        notice.body.addWidget(label(
            "Security notice",
            "h3",
        ))
        notice.body.addWidget(label(
            "Plugins are third-party code and are not OS-sandboxed. Enabling one runs it "
            "with your Windows account's permissions. Only enable code from developers you trust.",
            "muted", True,
        ))
        if self.trust_store_error:
            notice.body.addWidget(label(
                f"Publisher trust store could not be loaded: {self.trust_store_error}",
                "muted", True,
            ))
        root.addWidget(notice)

        content = QWidget()
        self.plugin_layout = QVBoxLayout(content)
        self.plugin_layout.setContentsMargins(0, 0, 8, 12)
        self.plugin_layout.setSpacing(12)
        root.addWidget(scrolled(content), 1)
        self.refresh()

    def refresh(self):
        while self.plugin_layout.count():
            item = self.plugin_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        try:
            plugins = self.registry.list_plugins()
        except PluginError as exc:
            self._show_error(str(exc))
            plugins = []
        if not plugins:
            empty = Card(20, 8)
            empty.body.addWidget(label("No plugins installed", "h2"))
            empty.body.addWidget(label(
                "Install a plugin package (.zip) to add desktop application automation.",
                "muted", True,
            ))
            self.plugin_layout.addWidget(empty)
        for plugin in plugins:
            card = Card(18, 10)
            heading = QHBoxLayout()
            heading.addWidget(label(plugin.manifest.name, "h2"))
            heading.addWidget(Badge(f"v{plugin.manifest.version}", "neutral"))
            heading.addWidget(Badge(plugin.manifest.runtime.title(), "accent"))
            heading.addStretch()
            heading.addWidget(Badge("Enabled" if plugin.enabled else "Disabled",
                                    "ok" if plugin.enabled else "neutral"))
            card.body.addLayout(heading)
            card.body.addWidget(label(
                plugin.manifest.description or "No description provided.",
                "muted", True,
            ))
            meta = []
            if plugin.manifest.author:
                meta.append(f"By {plugin.manifest.author}")
            if plugin.manifest.target_apps:
                meta.append("Apps: " + ", ".join(plugin.manifest.target_apps))
            if plugin.manifest.permissions:
                meta.append("Requests: " + ", ".join(plugin.manifest.permissions))
            card.body.addWidget(label("  ·  ".join(meta) or plugin.manifest.plugin_id, "caption", True))

            actions = QHBoxLayout()
            toggle = IconButton(
                "stop" if plugin.enabled else "play",
                "Disable" if plugin.enabled else "Enable",
                "danger" if plugin.enabled else "primary",
                14,
            )
            toggle.clicked.connect(
                lambda _=False, plugin_id=plugin.manifest.plugin_id:
                self._toggle(plugin_id))
            actions.addWidget(toggle)
            if plugin.enabled:
                run = IconButton("play", "Run action", "", 14)
                run.clicked.connect(
                    lambda _=False, plugin_id=plugin.manifest.plugin_id:
                    self._run_action(plugin_id))
                actions.addWidget(run)
            actions.addStretch()
            uninstall = IconButton("x", "Uninstall", "danger", 14)
            uninstall.clicked.connect(
                lambda _=False, plugin_id=plugin.manifest.plugin_id:
                self._uninstall(plugin_id))
            actions.addWidget(uninstall)
            card.body.addLayout(actions)
            self.plugin_layout.addWidget(card)
        self.plugin_layout.addStretch()

    def _install(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Install plugin package", "",
            "OfficeMind plugin packages (*.ofmplugin *.zip)")
        if not filename:
            return
        if Path(filename).suffix.lower() == ".ofmplugin":
            try:
                package_info = self.packages.validate(Path(filename))
            except PackageError as exc:
                self._show_error(str(exc))
                return
            signature = package_info["signature_status"]
            declared = package_info["security"].get("permissions", [])
            trust = (
                "The package signature is trusted and verified."
                if signature == "verified"
                else f"The package signature is {signature}; its publisher is not verified."
            )
            answer = QMessageBox.question(
                self, "Review plugin package",
                f"{trust}\n\nDeclared permissions: "
                f"{', '.join(declared) if declared else 'None'}\n\n"
                "Install this package disabled? Review its source before enabling it.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            plugin = self.registry.install_archive(Path(filename))
        except PluginError as exc:
            self._show_error(str(exc))
            return
        QMessageBox.information(
            self, "Plugin installed",
            f"{plugin.manifest.name} v{plugin.manifest.version} was installed disabled. "
            "Review its permissions and enable it when you trust the source.",
        )
        self.refresh()

    def _toggle(self, plugin_id: str):
        try:
            plugin = self.registry.get_plugin(plugin_id)
            if plugin.enabled:
                self.registry.set_enabled(plugin_id, False)
            else:
                permissions = self._permission_consent(plugin)
                if permissions is None:
                    return
                self.registry.set_enabled(plugin_id, True, permissions)
        except PluginError as exc:
            self._show_error(str(exc))
        self.refresh()

    def _permission_consent(self, plugin):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Enable {plugin.manifest.name}")
        layout = QVBoxLayout(dialog)
        warning = QLabel(
            "This code is not sandboxed. It can access files, network resources, and "
            "other applications using your Windows account, even if you leave these "
            "permission boxes unchecked. Continue only if you trust the plugin source."
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addWidget(QLabel("Grant declared host permissions:"))
        checks = []
        for permission in plugin.manifest.permissions:
            checkbox = QCheckBox(permission)
            checkbox.setChecked(True)
            checks.append(checkbox)
            layout.addWidget(checkbox)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = IconButton("", "Cancel")
        cancel.clicked.connect(dialog.reject)
        enable = IconButton("check", "Enable plugin", "primary", 14)
        enable.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(enable)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return {checkbox.text() for checkbox in checks if checkbox.isChecked()}

    def _uninstall(self, plugin_id: str):
        try:
            plugin = self.registry.get_plugin(plugin_id)
        except PluginError as exc:
            self._show_error(str(exc))
            self.refresh()
            return
        answer = QMessageBox.question(
            self, "Uninstall plugin",
            f"Uninstall {plugin.manifest.name}? This removes its installed files.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.registry.uninstall(plugin_id)
        except PluginError as exc:
            self._show_error(str(exc))
        self.refresh()

    def _run_action(self, plugin_id: str):
        action, accepted = QInputDialog.getText(self, "Run plugin action", "Action name:")
        if not accepted or not action.strip():
            return
        payload_text, accepted = QInputDialog.getMultiLineText(
            self, "Plugin JSON payload", "Payload (JSON object):", "{}")
        if not accepted:
            return
        try:
            payload = json.loads(payload_text)
            if not isinstance(payload, dict):
                raise ValueError("Payload must be a JSON object.")
        except (json.JSONDecodeError, ValueError, PluginError) as exc:
            self._show_error(str(exc))
            return
        if self._action_worker and self._action_worker.isRunning():
            self._show_error("Wait for the current plugin action to finish.")
            return
        self._action_worker = PluginActionWorker(
            self.registry, plugin_id, action, payload)
        self._action_worker.succeeded.connect(self._show_action_result)
        self._action_worker.failed.connect(self._show_error)
        self._action_worker.finished.connect(self._action_finished)
        self._action_worker.start()

    def _show_action_result(self, response: str):
        QMessageBox.information(self, "Plugin response", response)

    def _action_finished(self):
        self._action_worker = None

    def _show_error(self, message: str):
        QMessageBox.critical(self, "Plugin Manager", message)
