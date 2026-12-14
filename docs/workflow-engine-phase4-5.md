# Workflow engine: advanced logic and background execution

This page covers Phase 4 (loops, branches, variables, sub-workflows) and Phase 5
(durable queue, workers, schedules, recovery).

## Phase 4: advanced logic

The executor no longer visits each node once in a fixed order. It keeps a queue of
**activations**. One activation is one node, one scope and one input. A node can run
many times, in different scopes, so a loop does not need one node per record.

| Feature | How it works |
| --- | --- |
| Branching | If/Else and Switch return an output port; only that port's connections run. |
| Looping | The Loop node makes one child scope per item. The body runs in each scope. |
| Merge | A node with several inputs waits until every input is delivered or closed. |
| Wait | Wait for seconds, or until an ISO date and time. |
| Retry | Each node setting has `retries` (0–5); the engine retries that node. |
| Error branch | Set *If this step fails* to **Route to the error branch**. The failure follows the node's port 1, or the port set in `error_port`. A node has one output on the canvas, so use this only for flows a person wired by hand. |
| Sub-workflows | The Sub-workflow node runs another `.flow` file with the current data and returns its run record. |
| Variables | Set variables writes flat names and a `vars` object for later steps. |
| Expressions | `{{ }}` values, described below. |

### Example: one email per employee

```
Manual trigger → Get employees → Loop (each item) → Send email → ? done → Finish
```

* `Get employees` returns a list in `{{rows}}`.
* `Loop` has `source = {{rows}}`. Its **each item** output goes to `Send email`.
  The email body uses `{{item.email}}` and `{{item.name}}`.
* The email node runs once per employee. There is one email node, not one hundred.
* The Loop's **done** output runs once, after all items, with the results in
  `{{items}}` (the Loop's *Save the results as* name).

An empty list skips the body and runs only the **done** output.

### Expressions

| Expression | Value |
| --- | --- |
| `{{customer.name}}` | A value in the run data |
| `{{$json.customer.name}}` | The same value |
| `{{$vars.total}}` | A workflow variable |
| `{{$node["Get rows"].id}}` | An earlier node's output, by name or id |
| `{{$item.email}}` | The current loop item |
| `{{$now}}` | Now, ISO 8601 |
| `{{$today}}` | Today, `YYYY-MM-DD` |
| `{{$run.id}}`, `{{$flow.id}}` | The run and workflow ids |

One expression alone keeps its type (a number stays a number). Text around it
becomes text. A missing value becomes an empty string.

### Limits and safety

* A node may run 1000 times in one scope; after that the run stops with an error.
* Sub-workflows nest up to 5 levels, so a workflow that calls itself stops.
* The run has a step limit (`max_steps`, default 500) as a final guard.
* The graph validator still refuses a cycle in the connections. Use the Loop node
  for repetition; the engine's re-entry is per loop item.

## Phase 5: execution management

```
Trigger manager → execution queue (SQLite) → worker 1 / 2 / 3 → run history (SQLite)
```

The code is in `app/automation/runtime/`:

| File | Job |
| --- | --- |
| `store.py` | `ExecutionStore`: SQLite queue, steps and schedule keys. WAL, leases, retries, cancel, recover. |
| `worker.py` | `Worker`: claim a job, run the Phase 4 engine, save each step, retry on error. |
| `manager.py` | `ExecutionManager`: owns the store and the workers; `enqueue`, `webhook`, `tick`, `cancel`, `wait`. |
| `triggers.py` | `TriggerManager`: manual, webhook, email and schedule events become queued runs. |

### Use it

```python
from app.automation.runtime import ExecutionManager, TriggerManager

manager = ExecutionManager(workspace, workers=2).start()
triggers = TriggerManager(manager)

run_id = triggers.manual(flow)                 # a person clicked Run
run_id = triggers.webhook(flow, request_json)  # an HTTP request arrived
triggers.tick(flows)                           # queue every due schedule

record = manager.wait(run_id, timeout=10)
print(record["status"], manager.steps(run_id))
manager.close()
```

`AutoRunner` accepts `manager=...`. When it is set, a due schedule is queued for a
worker instead of running on the clock thread.

### What the database keeps

* `executions`: workflow id and name, mode (`manual`, `webhook`, `email`,
  `schedule`, `approval`), input, status, attempt count, worker, lease, cancel flag,
  result and error.
* `steps`: every node result, written while the run goes, so a crash keeps history.
* `schedule_runs`: one row per scheduled minute, so a restart never repeats it.

The default file is `data/executions.db` inside the project. SQLite is enough for
the desktop app. A server can run one `ExecutionManager` per process against the
same file on a shared disk, or replace `ExecutionStore` with a Redis/PostgreSQL
queue later: the worker and manager interfaces stay the same.

### Statuses

`queued` → `running` → `success` / `error` / `waiting` / `stopped` / `cancelled`.
A failed attempt with tries left goes to `retrying` with a short backoff.

### Recovery

On `start()`, the manager calls `recover()`. A job whose worker stopped renewing its
lease goes back to `retrying`, or to `error` when it has no tries left. The run
continues from a fresh start; the saved steps show what was done before the crash.

### Cancellation

`cancel(run_id)` cancels a queued job at once. A running job gets a flag; the engine
checks it after each step and stops the run. A running step is never cut in the
middle of a network call.
