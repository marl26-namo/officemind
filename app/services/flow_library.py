"""All the workflows of one workspace, read from and written to ``workflows/*.flow``.

Plain Python, no Qt. The workflow list and the editor both use this.
"""
from __future__ import annotations

import re

from . import flows
from .workspace import Workspace, WorkspaceError


class FlowLibrary:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    # -- reading ---------------------------------------------------------
    def load(self, stem: str) -> dict:
        try:
            return flows.validate(self.workspace.load_flow(stem))
        except flows.FlowError as exc:
            raise WorkspaceError(f"{stem}.flow: {exc}") from exc

    def summaries(self) -> list[dict]:
        """One entry per file. A file that cannot be read is listed as failed, not hidden."""
        result = []
        for stem in self.workspace.flow_stems():
            try:
                flow = self.load(stem)
                flow["stem"], flow["error"] = stem, ""
            except (WorkspaceError, OSError) as exc:
                flow = {"stem": stem, "id": "", "name": stem, "status": "failed", "trigger": "",
                        "links": {"agent_id": "", "employee_id": "", "agent": {}},
                        "stats": {"runs": 0, "last_run": ""}, "nodes": [], "edges": [],
                        "error": str(exc)}
            result.append(flow)
        return result

    def name_taken(self, name: str, except_stem: str = "") -> bool:
        wanted = name.strip().lower()
        return any(s["name"].strip().lower() == wanted and s["stem"] != except_stem
                   for s in self.summaries())

    # -- writing ---------------------------------------------------------
    def create(self, name: str, *, agent_id: str = "", employee_id: str = "",
               agent: dict | None = None, trigger: str = "manual") -> tuple[str, dict]:
        flow = flows.new_flow(name, organisation_id=self.workspace.id, agent_id=agent_id,
                              employee_id=employee_id, agent=agent, trigger=trigger)
        stem = self.workspace.unique_flow_stem(name)
        self.workspace.save_flow(stem, flow)
        return stem, flow

    def save(self, stem: str, flow: dict) -> None:
        flows.touch(flow)
        flow.pop("stem", None)
        flow.pop("error", None)
        self.workspace.save_flow(stem, flow)

    def delete(self, stem: str) -> None:
        self.workspace.delete_flow(stem)

    def rename(self, stem: str, new_name: str) -> str:
        """Change the workflow's name and its file name; returns the new file stem."""
        flow = self.load(stem)
        flow["name"] = new_name.strip()
        wanted = self.workspace.stem_for(new_name)
        if re.fullmatch(re.escape(wanted) + r"(-\d+)?", stem):
            new_stem = stem                      # the file name already fits the new name
        else:
            new_stem = self.workspace.unique_flow_stem(new_name)
        self.save(stem, flow)
        if new_stem != stem:
            self.workspace.rename_flow(stem, new_stem)
        return new_stem
