"""Workflow library: templates, import and export, versions, team, variables, calendar.

This page holds the Phase 7 features in one place, so the editor stays simple.

* **Templates** – start a workflow from a ready example.
* **Import & export** – move workflows between workspaces, or copy one.
* **Versions** – see every save and restore an older one.
* **Team** – who may view, run or edit a workflow.
* **Variables** – values and secrets for ``{{env.NAME}}``.
* **Schedule** – the next starts of every workflow with a clock trigger.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ...automation.platform import WorkflowPlatform, templates
from ...automation.platform.access import ROLES
from ...services.workspace import Workspace
from ..responsive import PageMargins
from ..widgets import Card, IconButton, PageHeader, label


def _table(heads: list[str], widths: dict[int, int] | None = None) -> QTableWidget:
    t = QTableWidget(0, len(heads))
    t.setHorizontalHeaderLabels(heads)
    t.verticalHeader().setVisible(False)
    t.setShowGrid(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    h = t.horizontalHeader()
    h.setHighlightSections(False)
    h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for column, width in (widths or {}).items():
        h.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        t.setColumnWidth(column, width)
    return t


def _row(t: QTableWidget, values: list[str], data=None) -> None:
    r = t.rowCount()
    t.insertRow(r)
    t.setRowHeight(r, 40)
    for column, text in enumerate(values):
        item = QTableWidgetItem(str(text))
        if column == 0 and data is not None:
            item.setData(Qt.ItemDataRole.UserRole, data)
        t.setItem(r, column, item)


class LibraryPage(QWidget):
    open_workflow_requested = Signal(str)     # file stem

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.workspace = workspace
        self.platform = WorkflowPlatform(workspace) if workspace is not None else None
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        PageMargins(self, root)
        root.setSpacing(12)
        head = PageHeader("Workflow library",
                          "Templates, copies, versions, team access, variables and the schedule.")
        self.refresh_button = IconButton("refresh", "Refresh", "", 14)
        self.refresh_button.clicked.connect(self.refresh)
        head.add_action(self.refresh_button)
        root.addWidget(head)
        self.note = label("", "caption")
        root.addWidget(self.note)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._templates_tab(), "Templates")
        self.tabs.addTab(self._transfer_tab(), "Import & export")
        self.tabs.addTab(self._versions_tab(), "Versions")
        self.tabs.addTab(self._team_tab(), "Team")
        self.tabs.addTab(self._variables_tab(), "Variables")
        self.tabs.addTab(self._schedule_tab(), "Schedule")
        root.addWidget(self.tabs, 1)
        self.refresh()

    # ------------------------------------------------------------ helpers
    def set_workspace(self, workspace: Workspace | None) -> None:
        self.workspace = workspace
        self.platform = WorkflowPlatform(workspace) if workspace is not None else None
        self.refresh()

    def _say(self, text: str) -> None:
        self.note.setText(text)

    def _summaries(self) -> list[dict]:
        return self.platform.flows() if self.platform is not None else []

    def _fill_flows(self, combo: QComboBox) -> None:
        keep = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for flow in self._summaries():
            if flow.get("error"):
                continue
            combo.addItem(flow.get("name") or flow["stem"], flow["stem"])
        index = combo.findData(keep)
        combo.setCurrentIndex(max(0, index))
        combo.blockSignals(False)

    def _stem(self, combo: QComboBox) -> str:
        return str(combo.currentData() or "")

    def refresh(self) -> None:
        for combo in (getattr(self, "export_flow", None), getattr(self, "version_flow", None),
                      getattr(self, "share_flow", None)):
            if combo is not None:
                self._fill_flows(combo)
        self._fill_versions()
        self._fill_team()
        self._fill_variables()
        self._fill_schedule()
        self._say(f"{len(self._summaries())} workflow(s) in this workspace."
                  if self.platform is not None else "Open a workspace to use the library.")

    # ------------------------------------------------------------ templates
    def _templates_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        self.template_list = QListWidget()
        for item in templates.list_templates():
            row = QListWidgetItem(f"{item['name']}  ·  {item['category']}  —  "
                                  f"{item['description']}  ({item['steps']} steps)")
            row.setData(Qt.ItemDataRole.UserRole, item["id"])
            self.template_list.addItem(row)
        self.template_list.itemDoubleClicked.connect(lambda _: self._use_template())
        col.addWidget(self.template_list, 1)
        form = QHBoxLayout()
        self.template_name = QLineEdit(placeholderText="Name for the new workflow (optional)")
        form.addWidget(self.template_name, 1)
        use = IconButton("plus", "Use template", "primary", 14)
        use.clicked.connect(self._use_template)
        form.addWidget(use)
        col.addLayout(form)
        return page

    def _use_template(self) -> None:
        if self.platform is None:
            return
        item = self.template_list.currentItem()
        if item is None:
            self._say("Choose a template first.")
            return
        template_id = str(item.data(Qt.ItemDataRole.UserRole))
        name, ok = QInputDialog.getText(
            self, "Use template", "Name for the new workflow:",
            QLineEdit.EchoMode.Normal, self.template_name.text().strip()
            or next(t["name"] for t in templates.list_templates() if t["id"] == template_id))
        if not ok:
            return
        try:
            stem, flow = self.platform.create_from_template(template_id, name)
        except Exception as exc:                     # noqa: BLE001 - shown to the person
            QMessageBox.warning(self, "Use template", f"The workflow was not made.\n\n{exc}")
            return
        self.template_name.clear()
        self._say(f"Created {stem}.flow from the template. Add the account details, then run it.")
        self.open_workflow_requested.emit(stem)
        self.refresh()

    # ------------------------------------------------------------ transfer
    def _transfer_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(label("Workflow", "fieldLabel"))
        self.export_flow = QComboBox()
        self.export_flow.setMinimumWidth(240)
        row.addWidget(self.export_flow, 1)
        for text, icon, slot in (("Duplicate", "copy", self._duplicate),
                                 ("Export selected", "download", self._export_one),
                                 ("Export all", "archive", self._export_all),
                                 ("Import file…", "upload", self._import_file)):
            button = IconButton(icon if icon in ("download", "upload", "archive", "plus")
                                else "plus", text, "", 14)
            button.clicked.connect(slot)
            row.addWidget(button)
        col.addLayout(row)
        col.addWidget(label("The export preview shows the exact JSON file. A file holds "
                            "one workflow or several. Secrets are not included: connect the "
                            "account again after an import.", "caption", True))
        self.export_view = QPlainTextEdit(objectName="LogView")
        self.export_view.setReadOnly(True)
        self.export_view.setPlaceholderText("Choose Export to see the file here.")
        col.addWidget(self.export_view, 1)
        return page

    def _duplicate(self) -> None:
        if self.platform is None or not self._stem(self.export_flow):
            return
        try:
            stem, _copy = self.platform.duplicate(self._stem(self.export_flow))
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Duplicate", f"The copy was not made.\n\n{exc}")
            return
        self._say(f"Made {stem}.flow.")
        self.refresh()

    def _export_one(self) -> None:
        if self.platform is None or not self._stem(self.export_flow):
            return
        self.export_view.setPlainText(self.platform.export([self._stem(self.export_flow)]))
        self._save_export([self._stem(self.export_flow)])

    def _export_all(self) -> None:
        if self.platform is None:
            return
        stems = [f["stem"] for f in self._summaries() if not f.get("error")]
        if not stems:
            self._say("There is no workflow to export.")
            return
        self.export_view.setPlainText(self.platform.export(stems))
        self._save_export(stems)

    def _save_export(self, stems: list[str]) -> None:
        name = stems[0] if len(stems) == 1 else "workflows"
        path, _ = QFileDialog.getSaveFileName(self, "Export workflows", f"{name}.json",
                                              "Workflow files (*.json)")
        if not path:
            self._say("The export is shown here; no file was written.")
            return
        try:
            self.platform.export_file(path, stems)
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Export", f"The file was not written.\n\n{exc}")
            return
        self._say(f"Exported {len(stems)} workflow(s) to {path}.")

    def _import_file(self) -> None:
        if self.platform is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import workflows", "",
                                              "Workflow files (*.json);;All files (*)")
        if not path:
            return
        try:
            saved = self.platform.import_file(path)
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Import", f"The file was not imported.\n\n{exc}")
            return
        self._say(f"Imported {len(saved)} workflow(s). " +
                  ", ".join(f"{stem}.flow" for stem, _flow in saved))
        self.refresh()
        if saved:
            self.open_workflow_requested.emit(saved[0][0])

    # ------------------------------------------------------------ versions
    def _versions_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(label("Workflow", "fieldLabel"))
        self.version_flow = QComboBox()
        self.version_flow.setMinimumWidth(240)
        self.version_flow.currentIndexChanged.connect(lambda _: self._fill_versions())
        row.addWidget(self.version_flow, 1)
        self.restore_button = IconButton("refresh", "Restore this version", "outline", 14)
        self.restore_button.clicked.connect(self._restore_version)
        row.addWidget(self.restore_button)
        col.addLayout(row)
        self.version_table = _table(["Version", "Saved", "By", "Steps", "Note"],
                                    {0: 80, 1: 150, 2: 110, 3: 70})
        self.version_table.itemSelectionChanged.connect(self._compare_version)
        col.addWidget(self.version_table, 1)
        self.version_note = label("", "caption", True)
        col.addWidget(self.version_note)
        return page

    def _fill_versions(self) -> None:
        table = getattr(self, "version_table", None)
        if table is None:
            return
        table.setRowCount(0)
        if self.platform is None or not self._stem(self.version_flow):
            return
        try:
            rows = self.platform.version_history(self._stem(self.version_flow))
        except Exception:                            # noqa: BLE001 - a bad file is listed elsewhere
            rows = []
        for version in rows:
            _row(table, [version.get("number", ""), _when(version.get("created")),
                         version.get("author") or "You", version.get("nodes", 0),
                         version.get("note", "")], version.get("id"))
        if not rows:
            self.version_note.setText("No versions yet. A version is saved when the workflow "
                                      "changes.")

    def _restore_version(self) -> None:
        if self.platform is None:
            return
        row = self.version_table.currentRow()
        if row < 0:
            self._say("Choose a version first.")
            return
        version_id = self.version_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        stem = self._stem(self.version_flow)
        answer = QMessageBox.question(
            self, "Restore version",
            "Replace the workflow with this version? The current content is saved as a "
            "new version first, so nothing is lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            flow = self.platform.flow(stem)
            self.platform.save(stem, flow, note="Before a restore")
            self.platform.restore(stem, version_id)
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Restore", f"The version was not restored.\n\n{exc}")
            return
        self._say(f"Restored version {version_id} in {stem}.flow.")
        self.refresh()
        self.open_workflow_requested.emit(stem)

    def _compare_version(self) -> None:
        if self.platform is None:
            return
        row = self.version_table.currentRow()
        if row < 0:
            self.version_note.setText("")
            return
        version_id = self.version_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        try:
            diff = self.platform.versions.compare(version_id,
                                                  self.platform.flow(self._stem(self.version_flow)))
        except Exception:                            # noqa: BLE001
            self.version_note.setText("")
            return
        parts = []
        if diff["added"]:
            parts.append(f"Added since: {', '.join(diff['added'])}")
        if diff["removed"]:
            parts.append(f"Removed since: {', '.join(diff['removed'])}")
        if diff["changed"]:
            parts.append(f"Changed settings: {', '.join(diff['changed'])}")
        if diff["edges_before"] != diff["edges_after"]:
            parts.append(f"Connections: {diff['edges_before']} → {diff['edges_after']}")
        self.version_note.setText("  ·  ".join(parts) or "No change since this version.")

    # ------------------------------------------------------------ team
    def _team_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        add = QHBoxLayout()
        self.member_name = QLineEdit(placeholderText="Name")
        self.member_email = QLineEdit(placeholderText="Email (optional)")
        self.member_role = QComboBox()
        self.member_role.addItems(list(ROLES))
        self.member_role.setCurrentText("viewer")
        for widget in (self.member_name, self.member_email, self.member_role):
            add.addWidget(widget, 1)
        add_member = IconButton("plus", "Add person", "primary", 14)
        add_member.clicked.connect(self._add_member)
        add.addWidget(add_member)
        col.addLayout(add)

        self.team_table = _table(["Name", "Email", "Role"], {1: 220, 2: 100})
        self.team_table.setMaximumHeight(200)
        col.addWidget(self.team_table)

        share = QHBoxLayout()
        share.addWidget(label("Share", "fieldLabel"))
        self.share_flow = QComboBox()
        self.share_member = QComboBox()
        self.share_role = QComboBox()
        self.share_role.addItems(["runner", "viewer", "editor", "owner"])
        for widget in (self.share_flow, self.share_member, self.share_role):
            widget.setMinimumWidth(140)
            share.addWidget(widget, 1)
        do_share = IconButton("users", "Share", "", 14)
        do_share.clicked.connect(self._share)
        share.addWidget(do_share)
        remove = IconButton("trash", "", "danger", 14, "Remove the selected person")
        remove.clicked.connect(self._remove_member)
        share.addWidget(remove)
        col.addLayout(share)
        self.shared_label = label("", "caption", True)
        col.addWidget(self.shared_label)

        limits = QHBoxLayout()
        limits.addWidget(label("Runs per day", "fieldLabel"))
        self.limit_value = QLineEdit(placeholderText="0 = no limit")
        self.limit_value.setMaximumWidth(130)
        limits.addWidget(self.limit_value)
        limit_button = IconButton("clock", "Set limit", "", 14)
        limit_button.clicked.connect(self._set_limit)
        limits.addWidget(limit_button)
        limits.addStretch()
        col.addLayout(limits)
        col.addStretch()
        return page

    def _fill_team(self) -> None:
        if not hasattr(self, "team_table"):
            return
        self.team_table.setRowCount(0)
        if self.platform is None:
            return
        people = self.platform.access.members()
        for person in people:
            _row(self.team_table, [person.get("name", ""), person.get("email", ""),
                                   person.get("role", "")], person.get("id"))
        self.share_member.clear()
        for person in people:
            self.share_member.addItem(f"{person.get('name')} ({person.get('role')})",
                                      person.get("id"))
        self._fill_shared()

    def _add_member(self) -> None:
        if self.platform is None:
            return
        try:
            person = self.platform.access.add_member(self.member_name.text(),
                                                     self.member_email.text(),
                                                     self.member_role.currentText())
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Add person", str(exc))
            return
        self.member_name.clear()
        self.member_email.clear()
        self._say(f"Added {person['name']} to the team.")
        self._fill_team()

    def _remove_member(self) -> None:
        if self.platform is None:
            return
        row = self.team_table.currentRow()
        if row < 0:
            self._say("Choose a person first.")
            return
        member_id = self.team_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.platform.access.remove_member(str(member_id))
        self._say("The person was removed from the team.")
        self._fill_team()

    def _share(self) -> None:
        if self.platform is None:
            return
        stem, member = self._stem(self.share_flow), self.share_member.currentData()
        if not stem or not member:
            self._say("Choose a workflow and a person first.")
            return
        try:
            self.platform.share(stem, str(member), self.share_role.currentText())
        except Exception as exc:                     # noqa: BLE001
            QMessageBox.warning(self, "Share", str(exc))
            return
        self._say("The workflow was shared.")
        self._fill_shared()

    def _fill_shared(self) -> None:
        if not hasattr(self, "shared_label"):
            return
        stem = self._stem(self.share_flow)
        if self.platform is None or not stem:
            self.shared_label.setText("")
            return
        shared = self.platform.shared_with(stem)
        self.shared_label.setText(
            "Shared with: " + ", ".join(f"{s.get('name')} ({s.get('role')})" for s in shared)
            if shared else "This workflow is not shared with anyone yet.")

    def _set_limit(self) -> None:
        if self.platform is None:
            return
        stem = self._stem(self.share_flow)
        if not stem:
            self._say("Choose a workflow first.")
            return
        try:
            per_day = int(self.limit_value.text().strip() or "0")
        except ValueError:
            self._say("Enter a whole number (0 means no limit).")
            return
        self.platform.set_limit(stem, per_day)
        self._say(f"Daily limit set to {per_day or 'no limit'} for {stem}.flow.")

    # ------------------------------------------------------------ variables
    def _variables_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        col.addWidget(label("A workflow uses these values as {{env.NAME}}. A secret is never "
                            "shown, and never written to a .flow file.", "caption", True))
        self.var_table = _table(["Name", "Value", "Kind"], {1: 260, 2: 90})
        col.addWidget(self.var_table, 1)
        form = QHBoxLayout()
        self.var_name = QLineEdit(placeholderText="NAME")
        self.var_value = QLineEdit(placeholderText="Value")
        self.var_secret = QCheckBox("Secret")
        self.var_name.setMaximumWidth(200)
        for widget in (self.var_name, self.var_value, self.var_secret):
            form.addWidget(widget, 1)
        add = IconButton("plus", "Save", "primary", 14)
        add.clicked.connect(self._save_variable)
        form.addWidget(add)
        delete = IconButton("trash", "", "danger", 14, "Delete the selected variable")
        delete.clicked.connect(self._delete_variable)
        form.addWidget(delete)
        col.addLayout(form)
        return page

    def _fill_variables(self) -> None:
        if not hasattr(self, "var_table"):
            return
        self.var_table.setRowCount(0)
        if self.platform is None:
            return
        for variable in self.platform.environment.all():
            _row(self.var_table, [variable["name"], variable["value"],
                                  "Secret" if variable["secret"] else "Value"],
                 variable["name"])

    def _save_variable(self) -> None:
        if self.platform is None:
            return
        try:
            self.platform.environment.set(self.var_name.text(), self.var_value.text(),
                                          secret=self.var_secret.isChecked())
        except Exception as exc:                     # noqa: BLE001
            self._say(str(exc))
            return
        self.var_name.clear()
        self.var_value.clear()
        self.var_secret.setChecked(False)
        self._say("The variable was saved.")
        self._fill_variables()

    def _delete_variable(self) -> None:
        if self.platform is None:
            return
        row = self.var_table.currentRow()
        if row < 0:
            return
        name = self.var_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.platform.environment.delete(str(name))
        self._say(f"Deleted {name}.")
        self._fill_variables()

    # ------------------------------------------------------------ schedule
    def _schedule_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(16, 16, 16, 12)
        col.setSpacing(10)
        col.addWidget(label("The next 30 days. A paused workflow keeps its times but does not "
                            "start until it is activated.", "caption", True))
        self.schedule_list = QListWidget()
        col.addWidget(self.schedule_list, 1)
        return page

    def _fill_schedule(self) -> None:
        if not hasattr(self, "schedule_list"):
            return
        self.schedule_list.clear()
        if self.platform is None:
            return
        try:
            events = self.platform.schedule(days=30)
        except Exception:                            # noqa: BLE001
            events = []
        if not events:
            self.schedule_list.addItem("No workflow has a clock trigger yet.")
            return
        for event in events[:300]:
            mark = "●" if event.get("active") else "○"
            item = QListWidgetItem(f"{mark}  {_when(event['when'])}   {event['flow']}"
                                   + ("" if event.get("active") else "   (paused)"))
            item.setData(Qt.ItemDataRole.UserRole, event.get("node_id"))
            self.schedule_list.addItem(item)
        if len(events) > 300:
            self.schedule_list.addItem(f"… and {len(events) - 300} more")


def _when(text) -> str:
    try:
        return datetime.fromisoformat(str(text)).strftime("%a %d %b, %H:%M")
    except (TypeError, ValueError):
        return str(text or "—")
