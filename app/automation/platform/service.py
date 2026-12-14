"""One front door for the workflow library.

The screens call this class instead of touching the file stores one by one:

* create a workflow from a template;
* duplicate, export and import workflows;
* keep a version on every real change, and restore one;
* team access, execution limits, environment variables and the schedule calendar.

Plain Python, no Qt.
"""
from __future__ import annotations

from pathlib import Path

from ...services import flows
from ...services.flow_library import FlowLibrary
from ...services.workspace import WorkspaceError
from . import calendar, templates, transfer
from .access import AccessStore, ExecutionLimits, is_active, set_active
from .environment import Environment
from .versions import VersionStore


class WorkflowPlatform:
    def __init__(self, workspace):
        self.workspace = workspace
        self.library = FlowLibrary(workspace) if workspace is not None else None
        self.versions = VersionStore(workspace) if workspace is not None else None
        self.access = AccessStore(workspace) if workspace is not None else None
        self.limits = ExecutionLimits(workspace) if workspace is not None else None
        self.environment = Environment(workspace)

    # -- workflows -------------------------------------------------------
    def flows(self) -> list[dict]:
        return self.library.summaries() if self.library is not None else []

    def flow(self, stem: str) -> dict:
        if self.library is None:
            raise WorkspaceError("Open a workspace first.")
        return self.library.load(stem)

    def save(self, stem: str, flow: dict, *, author: str = "",
             note: str = "") -> bool:
        """Save and keep a version when the content really changed."""
        if self.library is None:
            raise WorkspaceError("Open a workspace first.")
        if self.versions is not None and self._changed(flow):
            self.versions.record(stem, flow, author=author, note=note)
        self.library.save(stem, flow)
        return True

    def _changed(self, flow: dict) -> bool:
        history = self.versions.history(str(flow.get("id") or ""))
        if not history:
            return True
        last = self.versions.get(history[0]["id"]) or {}
        return last.get("hash") != _hash(flow)

    def create_from_template(self, template_id: str, name: str = "", *,
                             agent_id: str = "", employee_id: str = "",
                             agent: dict | None = None) -> tuple[str, dict]:
        if self.library is None:
            raise WorkspaceError("Open a workspace first.")
        flow = templates.build(template_id, name, agent_id=agent_id,
                               employee_id=employee_id, agent=agent)
        stem = self.workspace.unique_flow_stem(flow["name"])
        if self.versions is not None:
            self.versions.record(stem, flow, note="From a template")
        self.library.save(stem, flow)
        return stem, flow

    def duplicate(self, stem: str, name: str = "") -> tuple[str, dict]:
        if self.library is None:
            raise WorkspaceError("Open a workspace first.")
        copy = transfer.duplicate(self.flow(stem), name)
        new_stem = self.workspace.unique_flow_stem(copy["name"])
        if self.versions is not None:
            self.versions.record(new_stem, copy, note=f"Copied from {stem}.flow")
        self.library.save(new_stem, copy)
        return new_stem, copy

    # -- import and export ----------------------------------------------
    def export(self, stems: list[str]) -> str:
        return transfer.to_json([self.flow(stem) for stem in stems])

    def export_file(self, path, stems: list[str]) -> str:
        return transfer.export_file(path, [self.flow(stem) for stem in stems])

    def import_text(self, text: str) -> list[tuple[str, dict]]:
        """Save each workflow in an export file. Returns ``(stem, flow)`` pairs."""
        if self.library is None:
            raise WorkspaceError("Open a workspace first.")
        saved = []
        for flow in transfer.from_json(text):
            stem = self.workspace.unique_flow_stem(flow["name"])
            if self.versions is not None:
                self.versions.record(stem, flow, note="Imported")
            self.library.save(stem, flow)
            saved.append((stem, flow))
        return saved

    def import_file(self, path) -> list[tuple[str, dict]]:
        return self.import_text(Path(path).read_text(encoding="utf-8"))

    # -- versions --------------------------------------------------------
    def version_history(self, stem: str) -> list[dict]:
        if self.versions is None:
            return []
        return self.versions.history(self.flow(stem).get("id", ""))

    def restore(self, stem: str, version_id: str) -> dict:
        if self.versions is None:
            raise WorkspaceError("Open a workspace first.")
        flow = self.versions.restore(version_id)
        flow["modified"] = flow.get("modified") or ""
        self.library.save(stem, flow)
        self.versions.record(stem, flow, note=f"Restored version {version_id}")
        return flow

    # -- activation, limits and access ----------------------------------
    def set_active(self, stem: str, active: bool) -> dict:
        flow = set_active(self.flow(stem), active)
        if self.library is not None:
            self.library.save(stem, flow)
        return flow

    def active(self, stem: str) -> bool:
        return is_active(self.flow(stem))

    def set_limit(self, stem: str, per_day: int) -> int:
        flow = self.flow(stem)
        return self.limits.set_limit(flow["id"], per_day)["per_day"]

    def limit(self, stem: str) -> int:
        return self.limits.limit(self.flow(stem)["id"])

    def share(self, stem: str, member_id: str, role: str = "runner") -> dict:
        return self.access.share(self.flow(stem)["id"], member_id, role)

    def shared_with(self, stem: str) -> list[dict]:
        return self.access.shared_with(self.flow(stem)["id"])

    # -- calendar --------------------------------------------------------
    def schedule(self, *, days: int = 31) -> list[dict]:
        return calendar.events(self.flows(), days=days)

    def schedule_month(self, year: int, month: int) -> dict:
        return calendar.month(self.flows(), year, month)


def _hash(flow: dict) -> str:
    from .versions import _hash as version_hash
    return version_hash(flow)
