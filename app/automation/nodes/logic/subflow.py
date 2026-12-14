"""Run another workflow as one step of this workflow.

The child workflow gets the data of this run as its input. Its last step's output
comes back as ``{{result}}`` (or the name in *Save the result as*). A child may call
another child, but the depth is limited, so two workflows that call each other stop
with a clear error instead of running forever.

Plain Python, no Qt.
"""
from __future__ import annotations

from ..base import NodeResult
from ..common import SpecNode, render_value

MAX_DEPTH = 5


class SubWorkflowNode(SpecNode):
    type = "sub_workflow"
    profile = "sub_workflow"
    category = "logic"

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        if not str(config.get("flow_id") or "").strip():
            return ["Choose the workflow to run."]
        return []

    def execute(self, node, config, context, runtime):
        wanted = render_value(config.get("flow_id") or "", context).strip()
        if not wanted:
            return NodeResult("error", note="Choose the workflow to run.")
        workspace = getattr(runtime, "workspace", None)
        if workspace is None:
            return NodeResult("error", note="A sub-workflow needs a project folder.")
        depth = int(getattr(runtime, "subflow_depth", 0) or 0)
        if depth >= MAX_DEPTH:
            return NodeResult("error", note=f"Sub-workflows are nested more than {MAX_DEPTH} "
                                            "levels deep. Check for a workflow that calls itself.")
        flow = self._load(workspace, wanted)
        if flow is None:
            return NodeResult("error", note=f"There is no workflow called '{wanted}'.")
        from ...engine.executor import WorkflowExecutor
        services = runtime.services()
        services["subflow_depth"] = depth + 1
        child = WorkflowExecutor(
            flow, dry_run=getattr(runtime, "dry_run", True),
            run_id=getattr(runtime, "run_id", ""), validate=False, **services)
        outcome = child.run(context.snapshot())
        name = str(config.get("save_as") or "result")
        output = {name: outcome, "status": outcome.get("status", "")}
        note = f"Ran '{flow.get('name') or wanted}': {outcome.get('status', '')}."
        if outcome.get("status") == "error":
            return NodeResult("error", output=output,
                              note=note + " " + str(outcome.get("error") or ""))
        return NodeResult(output=output, note=note)

    @staticmethod
    def _load(workspace, wanted: str) -> dict | None:
        """A workflow by id, by name or by file name."""
        try:
            stems = workspace.flow_stems()
        except Exception:                     # a missing folder is an empty folder
            return None
        for stem in stems:
            try:
                flow = workspace.load_flow(stem)
            except Exception:                 # one bad file must not stop the search
                continue
            if not isinstance(flow, dict):
                continue
            if wanted in (str(flow.get("id") or ""), str(flow.get("name") or ""), stem):
                return flow
        return None
