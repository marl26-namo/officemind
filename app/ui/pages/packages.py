"""OfficeMind package browser, import/export tools, and backup controls."""
from __future__ import annotations

import json
import hashlib
import html
import shutil
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QMessageBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...services.packages import (
    BackupManager, PackageError, PackageManager, SUPPORTED_FORMATS,
    load_trusted_signers, save_trusted_signers,
)
from ..theme import theme
from ..responsive import PageMargins
from ..widgets import Card, IconButton, PageHeader, label


class FilePackagesPage(QWidget):
    def __init__(self):
        super().__init__()
        data_path = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation)
        self.app_data = Path(data_path)
        self.package_dir = self.app_data / "packages"
        self.package_dir.mkdir(parents=True, exist_ok=True)
        self.settings = QSettings("OfficeMind", "OfficeMindAI")
        self.trusted_key_path = self.app_data / "trusted_publishers.json"
        self.trust_store_error = None
        try:
            self.trusted_signers = load_trusted_signers(self.trusted_key_path)
        except PackageError as exc:
            self.trusted_signers = {}
            self.trust_store_error = str(exc)
        self.packages = PackageManager(trusted_signers=self.trusted_signers)
        self.backups = BackupManager(self.app_data, self.settings)
        self.selected_path: Path | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        PageMargins(self, root)
        root.setSpacing(14)
        header = PageHeader(
            "File Packages & Backups",
            "Browse, validate, import, export, and restore portable OfficeMind files.",
        )
        self.import_button = IconButton("upload", "Import", "", 14)
        self.import_button.clicked.connect(self._import_package)
        header.add_action(self.import_button)
        trust_button = IconButton("shield", "Trusted publishers", "", 14)
        trust_button.clicked.connect(self._trust_publisher)
        header.add_action(trust_button)
        self.create_button = IconButton("plus", "Create package", "", 14)
        self.create_button.clicked.connect(self._create_package)
        header.add_action(self.create_button)
        settings_export = IconButton("download", "Export settings", "", 14)
        settings_export.clicked.connect(self._export_settings)
        header.add_action(settings_export)
        self.backup_button = IconButton("download", "Create backup", "primary", 14)
        self.backup_button.clicked.connect(self._create_backup)
        header.add_action(self.backup_button)
        root.addWidget(header)
        if self.trust_store_error:
            root.addWidget(label(
                f"Publisher trust store could not be loaded: {self.trust_store_error}",
                "muted", True))

        schedule = Card(14, 8)
        schedule_row = QHBoxLayout()
        schedule_row.addWidget(label("Automatic backup", "h3"))
        schedule_row.addWidget(label(
            "Runs while OfficeMind AI is open; automatic backups are not password-protected.",
            "caption"))
        schedule_row.addStretch()
        self.schedule_combo = QComboBox()
        self.schedule_combo.addItems(["Off", "Daily", "Weekly"])
        self.schedule_combo.setCurrentText(
            self.settings.value("packages/backup_schedule", "Off"))
        self.schedule_combo.currentTextChanged.connect(self._save_schedule)
        schedule_row.addWidget(self.schedule_combo)
        choose_destination = IconButton("folder", "Backup location", "", 14)
        choose_destination.clicked.connect(self._choose_backup_directory)
        schedule_row.addWidget(choose_destination)
        schedule.body.addLayout(schedule_row)
        root.addWidget(schedule)

        content = QHBoxLayout()
        content.setSpacing(14)
        list_card = Card(14, 8)
        list_card.body.addWidget(label("SUPPORTED PACKAGES", "section"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search package names…")
        self.search.textChanged.connect(self.refresh)
        list_card.body.addWidget(self.search)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Package", "Type", "Version", "Size"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        list_card.body.addWidget(self.table, 1)
        row_actions = QHBoxLayout()
        self.validate_button = IconButton("check", "Validate", "", 14)
        self.validate_button.clicked.connect(self._validate_selected)
        row_actions.addWidget(self.validate_button)
        self.export_button = IconButton("upload", "Export", "", 14)
        self.export_button.clicked.connect(self._export_selected)
        row_actions.addWidget(self.export_button)
        self.restore_button = IconButton("refresh", "Restore backup", "danger", 14)
        self.restore_button.clicked.connect(self._restore_selected)
        row_actions.addWidget(self.restore_button)
        list_card.body.addLayout(row_actions)
        content.addWidget(list_card, 3)

        preview_card = Card(14, 8)
        preview_card.body.addWidget(label("PACKAGE DETAILS", "section"))
        self.details = QLabel("Select a package to inspect its manifest and contents.")
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop)
        preview_card.body.addWidget(self.details)
        self.contents = QListWidget()
        preview_card.body.addWidget(self.contents, 1)
        content.addWidget(preview_card, 2)
        root.addLayout(content, 1)

        self.schedule_timer = QTimer(self)
        self.schedule_timer.setInterval(60_000)
        self.schedule_timer.timeout.connect(self._run_scheduled_backup)
        self.schedule_timer.start()
        self.refresh()

    def refresh(self):
        query = self.search.text().strip().casefold()
        self.table.setRowCount(0)
        self.selected_path = None
        files = sorted(
            (path for path in self.package_dir.iterdir()
             if path.is_file() and path.suffix.lower() in SUPPORTED_FORMATS
             and query in path.name.casefold()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for path in files:
            row = self.table.rowCount()
            self.table.insertRow(row)
            info = self._inspect(path)
            version = str(info.get("package_version", "Unknown")) if info else "Invalid"
            for column, value in enumerate((
                path.name,
                path.suffix.lower(),
                version,
                _format_size(path.stat().st_size),
            )):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, str(path))
                self.table.setItem(row, column, item)
        if self.table.rowCount():
            self.table.selectRow(0)
        else:
            self.details.setText("No packages found. Import or create an OfficeMind package.")
            self.contents.clear()

    def _inspect(self, path: Path) -> dict | None:
        try:
            return self.packages.inspect(path)
        except PackageError:
            return None

    def _selection_changed(self):
        items = self.table.selectedItems()
        if not items:
            self.selected_path = None
            return
        self.selected_path = Path(items[0].data(Qt.ItemDataRole.UserRole))
        try:
            manifest = self.packages.inspect(self.selected_path)
        except PackageError as exc:
            self.details.setText(f"Package validation failed:\n{exc}")
            self.contents.clear()
            return
        metadata = manifest.get("metadata", {})
        self.details.setText(
            f"<b>{html.escape(self.selected_path.name)}</b><br>"
            f"Type: {manifest['package_type']}<br>"
            f"Package version: {manifest['package_version']}<br>"
            f"Created: {manifest['created_at']}<br>"
            f"Author: {html.escape(manifest.get('author') or 'Unknown')}<br>"
            f"Description: {html.escape(manifest.get('description') or '—')}<br>"
            f"Files: {len(manifest['files'])}<br>"
            f"Backup components: {', '.join(metadata.get('components', [])) or '—'}<br>"
            f"Password protected: {'Yes' if metadata.get('encrypted') else 'No'}<br>"
            f"Digital signature: {manifest.get('signature_status', 'unknown')}"
        )
        self.contents.clear()
        for name, digest in manifest["files"].items():
            self.contents.addItem(f"{name}   ·   SHA-256 {digest[:16]}…")

    def _import_package(self):
        patterns = " ".join(f"*{suffix}" for suffix in SUPPORTED_FORMATS)
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import OfficeMind package", "", f"OfficeMind packages ({patterns})")
        if not filename:
            return
        source = Path(filename)
        try:
            self.packages.validate(source)
            apply_settings = False
            if source.suffix.lower() == ".ofmsettings":
                apply_settings = QMessageBox.question(
                    self, "Import settings",
                    "Apply preferences and AI provider model/endpoint configuration from this "
                    "package? Credentials and API keys are never imported.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                ) == QMessageBox.StandardButton.Yes
            destination = self.package_dir / source.name
            if source.resolve() != destination.resolve():
                shutil.copy2(source, destination)
            if apply_settings:
                self.backups.import_settings_package(destination)
                saved_theme = self.settings.value("theme", "dark")
                if saved_theme in ("dark", "light"):
                    theme.set_theme(saved_theme)
            imported_to = self._extract_imported_content(destination)
        except (PackageError, OSError) as exc:
            self._error(str(exc))
            return
        self.refresh()
        suffix = f"\n\nContents extracted to:\n{imported_to}" if imported_to else ""
        QMessageBox.information(
            self, "Package imported", f"Imported {source.name}.{suffix}")

    def _extract_imported_content(self, package_path: Path) -> Path | None:
        destination_folders = {
            ".ofmproject": "projects",
            ".ofmworkflow": "workflows",
            ".ofmtheme": "themes",
            ".ofmtemplate": "templates",
            ".ofmprofile": "profiles",
            ".ofmagent": "agents",
            ".ofmsettings": "settings-imports",
            ".ofmdata": "data-imports",
        }
        folder = destination_folders.get(package_path.suffix.lower())
        if folder is None:
            return None
        manifest = self.packages.inspect(package_path)
        name = f"{package_path.stem}-{manifest['package_version']}"
        destination = self.app_data / folder / name
        if destination.exists():
            return None
        self.packages.extract(package_path, destination)
        return destination

    def _create_package(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose package content folder")
        if not folder:
            return
        package_types = [extension for extension in SUPPORTED_FORMATS
                         if extension != ".ofmbackup"]
        extension, accepted = QInputDialog.getItem(
            self, "Package type", "Choose a package format:",
            package_types, 1, False)
        if not accepted:
            return
        source_root = Path(folder)
        source_files = {
            path.relative_to(source_root).as_posix(): path
            for path in source_root.rglob("*") if path.is_file()
        }
        metadata = {}
        permissions = []
        package_version = "1.0.0"
        if extension == ".ofmplugin":
            try:
                plugin_manifest = json.loads((source_root / "plugin.json").read_text("utf-8"))
                if not isinstance(plugin_manifest, dict):
                    raise ValueError("plugin.json must contain a JSON object.")
                metadata["plugin_id"] = plugin_manifest["id"]
                permissions = plugin_manifest.get("permissions", [])
                package_version = plugin_manifest["version"]
            except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
                self._error(f"A plugin package requires a valid root plugin.json: {exc}")
                return
        else:
            package_version, accepted = QInputDialog.getText(
                self, "Package version", "Version:", text=package_version)
            if not accepted or not package_version.strip():
                return
        destination, _ = QFileDialog.getSaveFileName(
            self, "Create OfficeMind package",
            str(self.package_dir / f"{source_root.name}{extension}"),
            f"OfficeMind package (*{extension})",
        )
        if not destination:
            return
        path = Path(destination)
        if path.suffix.lower() != extension:
            path = path.with_suffix(extension)
        try:
            self.packages.create(
                path, extension, source_files,
                description=f"OfficeMind {SUPPORTED_FORMATS[extension]}",
                metadata=metadata,
                permissions=permissions,
                package_version=package_version,
            )
            if path.parent == self.package_dir:
                self.refresh()
            QMessageBox.information(self, "Package created", f"Created {path}.")
        except PackageError as exc:
            self._error(str(exc))

    def _export_settings(self):
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export OfficeMind settings",
            str(self.package_dir / "OfficeMind-settings.ofmsettings"),
            "OfficeMind settings (*.ofmsettings)",
        )
        if not destination:
            return
        path = Path(destination)
        if path.suffix.lower() != ".ofmsettings":
            path = path.with_suffix(".ofmsettings")
        try:
            self.backups.create_settings_package(path)
            QMessageBox.information(self, "Settings exported", f"Created {path}.")
        except PackageError as exc:
            self._error(str(exc))

    def _validate_selected(self):
        path = self.selected_path or self._choose_package()
        if path is None:
            return
        try:
            manifest = self.packages.validate(path)
        except PackageError as exc:
            self._error(str(exc))
            return
        QMessageBox.information(
            self, "Package validated",
            f"{path.name} passed manifest, path-safety, and SHA-256 integrity checks.\n"
            f"{len(manifest['files'])} files verified.",
        )

    def _export_selected(self):
        if not self.selected_path:
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export OfficeMind package", self.selected_path.name,
            f"OfficeMind package (*{self.selected_path.suffix})",
        )
        if destination:
            try:
                shutil.copy2(self.selected_path, destination)
            except OSError as exc:
                self._error(f"Could not export package: {exc}")

    def _create_backup(self):
        components = self._choose_components(set(BackupManager.COMPONENTS))
        if not components:
            return
        plugin_ids = None
        if "plugins" in components:
            available_plugins = self._installed_plugin_ids()
            plugin_ids = self._choose_plugin_ids(available_plugins, available_plugins)
            if plugin_ids is None:
                return
        default = self.package_dir / f"OfficeMind-{datetime.now():%Y%m%d-%H%M%S}.ofmbackup"
        destination, _ = QFileDialog.getSaveFileName(
            self, "Create application backup", str(default),
            "OfficeMind backups (*.ofmbackup)",
        )
        if not destination:
            return
        path = Path(destination)
        if path.suffix.lower() != ".ofmbackup":
            path = path.with_suffix(".ofmbackup")
        password, accepted = QInputDialog.getText(
            self, "Backup encryption",
            "Optional password (leave blank for an unencrypted backup):",
            QLineEdit.EchoMode.Password,
        )
        if not accepted:
            return
        try:
            self.backups.create_backup(
                path, components, password or None, plugin_ids=plugin_ids)
            self.refresh()
            QMessageBox.information(
                self, "Backup created",
                f"Created and verified backup at:\n{path}\n\n"
                "API keys in Windows Credential Manager are not included.",
            )
        except (PackageError, OSError) as exc:
            self._error(str(exc))

    def _restore_selected(self):
        path = self.selected_path
        if path is None or path.suffix.lower() != ".ofmbackup":
            path = self._choose_package(".ofmbackup")
        if path is None:
            return
        try:
            manifest = self.backups.inspect_backup(path)
        except PackageError as exc:
            self._error(str(exc))
            return
        available = set(manifest.get("metadata", {}).get(
            "components", BackupManager.COMPONENTS))
        available_plugins = set(manifest.get("metadata", {}).get("plugin_ids", []))
        components = self._choose_components(available)
        if not components:
            return
        plugin_ids = None
        if "plugins" in components:
            plugin_ids = self._choose_plugin_ids(available_plugins, available_plugins)
            if plugin_ids is None:
                return
        confirmation = QMessageBox.question(
            self, "Restore backup",
            "Restore these components?\n\n"
            + ", ".join(sorted(components))
            + "\n\nExisting matching data will be replaced. A failed restore is rolled back.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            return
        password = None
        if manifest["encrypted"]:
            password, accepted = QInputDialog.getText(
                self, "Unlock backup", "Backup password:", QLineEdit.EchoMode.Password)
            if not accepted:
                return
        try:
            result = self.backups.restore_backup(
                path, password=password, components=components, plugin_ids=plugin_ids)
        except (PackageError, OSError) as exc:
            self._error(str(exc))
            return
        QMessageBox.information(
            self, "Backup restored",
            "Restored: " + ", ".join(result["restored_components"]),
        )
        self.refresh()

    def _choose_components(self, defaults: set[str]) -> set[str]:
        dialog = QDialog(self)
        dialog.setWindowTitle("Choose backup components")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Select what to include or restore:"))
        checks = []
        for component in BackupManager.COMPONENTS:
            checkbox = QCheckBox(component.title())
            checkbox.setChecked(component in defaults)
            checkbox.setProperty("component", component)
            checks.append(checkbox)
            layout.addWidget(checkbox)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = IconButton("", "Cancel")
        cancel.clicked.connect(dialog.reject)
        accept = IconButton("check", "Continue", "primary", 14)
        accept.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return set()
        return {
            checkbox.property("component") for checkbox in checks if checkbox.isChecked()
        }

    def _installed_plugin_ids(self) -> set[str]:
        root = self.app_data / "plugins"
        if not root.is_dir():
            return set()
        return {
            path.name for path in root.iterdir()
            if path.is_dir() and not path.is_symlink() and not path.name.startswith(".")
        }

    def _choose_plugin_ids(
        self, available: set[str], defaults: set[str],
    ) -> set[str] | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Choose plugins")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Select plugins to include or restore:"))
        checks = []
        for plugin_id in sorted(available):
            checkbox = QCheckBox(plugin_id)
            checkbox.setChecked(plugin_id in defaults)
            checks.append(checkbox)
            layout.addWidget(checkbox)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = IconButton("", "Cancel")
        cancel.clicked.connect(dialog.reject)
        accept = IconButton("check", "Continue", "primary", 14)
        accept.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        layout.addLayout(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return {checkbox.text() for checkbox in checks if checkbox.isChecked()}

    def _choose_package(self, extension: str | None = None) -> Path | None:
        if extension:
            file_filter = f"OfficeMind package (*{extension})"
        else:
            patterns = " ".join(f"*{suffix}" for suffix in SUPPORTED_FORMATS)
            file_filter = f"OfficeMind packages ({patterns})"
        filename, _ = QFileDialog.getOpenFileName(self, "Select OfficeMind package", "", file_filter)
        return Path(filename) if filename else None

    def _choose_backup_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "Choose automatic backup location")
        if directory:
            self.settings.setValue("packages/backup_destination", directory)

    def _trust_publisher(self):
        key_id, accepted = QInputDialog.getText(
            self, "Trust publisher", "Publisher key id:")
        if not accepted or not key_id.strip():
            return
        key_text, accepted = QInputDialog.getText(
            self, "Trust publisher",
            "Ed25519 public key (64 hexadecimal characters):")
        if not accepted:
            return
        try:
            public_key = bytes.fromhex(key_text.strip())
            if len(public_key) != 32:
                raise ValueError("The key must contain exactly 32 bytes.")
        except ValueError as exc:
            self._error(f"Invalid public key: {exc}")
            return
        fingerprint = hashlib.sha256(public_key).hexdigest()
        answer = QMessageBox.question(
            self, "Confirm trusted publisher",
            f"Trust publisher '{key_id.strip()}' with fingerprint:\n{fingerprint}\n\n"
            "Verify this fingerprint with the publisher through a separate trusted channel.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.trusted_signers[key_id.strip()] = public_key
        try:
            save_trusted_signers(self.trusted_key_path, self.trusted_signers)
        except PackageError as exc:
            self._error(str(exc))
            return
        self.packages = PackageManager(trusted_signers=self.trusted_signers)
        self.refresh()

    def _save_schedule(self, value: str):
        self.settings.setValue("packages/backup_schedule", value)

    def _run_scheduled_backup(self):
        schedule = self.settings.value("packages/backup_schedule", "Off")
        destination = self.settings.value("packages/backup_destination", "")
        if schedule not in {"Daily", "Weekly"} or not destination:
            return
        now = datetime.now(timezone.utc)
        previous_text = self.settings.value("packages/backup_last_run", "")
        try:
            previous = datetime.fromisoformat(previous_text) if previous_text else None
        except ValueError:
            previous = None
        interval = 7 if schedule == "Weekly" else 1
        if previous is not None and (now - previous).total_seconds() < interval * 86400:
            return
        folder = Path(destination)
        path = folder / f"OfficeMind-auto-{now:%Y%m%d-%H%M%S}.ofmbackup"
        self.settings.setValue("packages/backup_last_run", now.isoformat())
        try:
            self.backups.create_backup(path)
        except (PackageError, OSError) as exc:
            self._error(f"Automatic backup failed: {exc}")
            return

    def _error(self, message: str):
        QMessageBox.critical(self, "OfficeMind Packages", message)


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"
