# Phase 1: the workflow engine

OfficeMind is a workflow automation platform. The engine is the base. An AI agent is
one optional node type. A workflow that uses no AI model runs the same way.

Phase 1 builds the base. This page shows how it is made and how to use it and extend it.

## What is in place

| Item | Where |
| --- | --- |
| A standard workflow structure | `app/automation/engine/graph.py` (nodes, edges, order) |
| A reliable node execution engine | `app/automation/engine/executor.py` |
| Input and output for every node | `app/automation/engine/context.py`, `NodeResult` |
| Connections between nodes | `Graph`, ports 0 and 1 for a condition |
| Execution order management | `Graph.topological_order()` |
| Validation before execution | `app/automation/engine/validator.py` |
| Start, stop and test execution | `WorkflowExecutor.stop()`, `RunManager`, `app/ui/run_worker.py` |
| Status for each node | `result["node_status"]` and each step's `status` |

## A run

1. The validator checks the workflow. An error stops the run before step one. A
   warning names a step with a setting still missing.
2. The graph gives one order. Each node comes after the nodes that feed it. A loop
   is refused, so a run always ends.
3. Each node gets its input, runs, and returns an output with a status.
4. A join waits for its branches. A condition follows only its chosen port. An
   approval pauses only its branch; the rest of the run goes on.
5. The run record holds one entry per step, plus one status for every node in the
   workflow.

Each step has the same shape:

```json
{
  "node_id": "n_02",
  "type": "http",
  "name": "Get customer",
  "input": {"customer_id": 102},
  "output": {"status": 200, "customer": "John"},
  "status": "success"
}
```

The run record also has `status` (success, error, waiting or stopped), `steps`,
`node_status`, `duration_ms` and, on a failure, `error`.

## Run a workflow from code

```python
from app.automation import WorkflowExecutor

result = WorkflowExecutor(flow, dry_run=True).run()
print(result["status"], result["node_status"])

# Stop a live run from another thread:
executor.stop()
```

`RunManager` adds the run history, the step list and the log:

```python
from app.automation import RunManager

manager = RunManager(run_store)          # run_store is optional
handle = manager.start(flow, mode="test", dry_run=True, background=True)
handle.wait()
manager.cancel(handle.run_id)
```

## Add a node kind

Write one class with one method. Do not change the engine.

```python
from app.automation import BaseNode, NodeResult, default_registry


class SlugNode(BaseNode):
    type = "slug"

    def validate(self, config, node=None):
        return [] if config.get("text") else ["Enter the text to convert."]

    def execute(self, node, config, context, runtime):
        text = context.render(config["text"])
        return NodeResult(output={"slug": "-".join(text.lower().split())})


default_registry().register(SlugNode)
```

The node then works in a flow with `"type": "slug"`. For an integration that speaks
HTTP, use `HttpNode`/`IntegrationNode` and only add a catalog entry.

## The existing node behaviour

The HTTP, mail, document, approval and agent steps already work and are tested in
`app/services/executor.py`. A thin adapter (`app/automation/nodes/legacy.py`) runs
them through the new interface. Nothing was rewritten, so older flows keep the same
behaviour.

The Code node is new: it runs in the engine itself (`nodes/logic/code.py`). Its code
sees the data as `items` and returns the data for the next step.

## What Phase 1 does not include

- Loops. A cycle is refused before the run. A loop node comes in a later phase.
- Durable queues and retries across a restart. The `RunManager` is in memory; the run
  history is on disk.
- The scheduler runs while the desktop app is open. The schedule logic is in
  `engine/scheduler.py` and is ready to move to a service in a later phase.

## Tests

```bash
python -m unittest tests.automation.test_engine -v
```
