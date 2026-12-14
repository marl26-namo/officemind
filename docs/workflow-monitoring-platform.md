# Monitoring, debugging and the workflow platform

This page covers Phase 6 (the execution screen) and Phase 7 (the workflow library).
Both use the same encrypted workspace as the `.flow` files.

## Phase 6: see what happened

Open **Executions** in the sidebar.

| What you see | Where it comes from |
| --- | --- |
| Every run, newest first | `data/executions.db` and the older `runs/*.json` files |
| Succeeded / Failed / Running / Waiting marks | the run status |
| Each step, its own time and its own mark | one step record per node visit |
| Input and output of the selected step | the saved step record, secrets masked |
| The real error | `app/automation/monitoring/errors.py` |
| Logs | `runs/<run id>.jsonl`, or lines made from the steps |
| Retry / Retry from the failed step | a new run in the queue |
| Stop | the queue asks the engine to stop after the current step |
| Test this step | one node, with the input the run gave it |

### A readable error

An integration often answers with a nested body. The screen shows the useful part:

```
Permission denied
Request had insufficient authentication scopes. (insufficientPermissions)
Check the scopes and permissions, or reconnect the integration.
```

The full output is still on the step, under **Output**. The reader in
`errors.py` knows these codes: 400, 401, 403, 404, 408, 409, 422, 429, 5xx, and
the words for a sign-in problem or an unreachable service.

### Retry

* **Retry** queues the saved workflow and the same input again.
* **From failed step** queues the same run, starting at the step that failed.
  The queue keeps `start_node` and `start_port` for this.

A run started from the editor keeps its own copy of the workflow in the run file,
so it can be retried after the `.flow` file changed.

### Code

| File | Job |
| --- | --- |
| `app/automation/monitoring/history.py` | `ExecutionHistory`: list, detail, logs, retry, stop, stats |
| `app/automation/monitoring/errors.py` | raw error → title, message, hint, code |
| `app/automation/monitoring/__init__.py` | `test_node(...)` with the same readable error |
| `app/ui/pages/runs.py` | the Executions screen |

```python
from app.automation.monitoring import ExecutionHistory

history = ExecutionHistory(workspace)
for run in history.list_runs(status="error"):
    print(run["id"], run["flow"], run["error"])

detail = history.detail(run_id)
for step in detail["steps"]:
    print(step["name"], step["duration_ms"], step["error_text"])

new_id = history.retry(run_id, manager, from_failed_step=True)
```

## Phase 7: the workflow library

Open **Library** in the sidebar. It has six tabs.

| Tab | What it does |
| --- | --- |
| Templates | Start a workflow from a common example. Six templates ship with the app. |
| Import & export | Duplicate a workflow, export one or all to JSON, import a file. |
| Versions | Every real save is a version. Compare and restore. |
| Team | People and roles: owner, editor, runner, viewer. Share a workflow. Set a daily run limit. |
| Variables | `{{env.NAME}}` values. A secret is stored separately and never shown. |
| Schedule | The next 30 days of clock starts, from the same rule the runner uses. |

### Templates

```
Daily summary email
Webhook alert
New employee welcome
Approval request
Invoice reminder
Document draft
```

A template is data in `app/automation/platform/templates.py`. It is built with
the normal node settings, so the result is a normal `.flow` file. The new
workflow gets fresh node and edge ids.

### Import, export and duplicate

A file is a small bundle:

```json
{"format": "officemind.flow.bundle", "version": 1,
 "exported": "2026-12-11T10:00:00+00:00",
 "flows": [{"format": "officemind.flow", "...": "..."}]}
```

* Import makes new ids, so the same file can be imported twice.
* A duplicate is named `… (copy)` and starts as a draft.
* Secrets are not in a `.flow` file, so connect the account again after an import.

### Versions

`versions/` keeps up to 50 versions per workflow. A version is made only when the
content changed (same hash, same version). Restore first saves the current content
as a new version, so nothing is lost.

### Team and limits

`AccessStore` keeps people, a role per person and a share per workflow. Rights:

| Role | View | Run | Edit | Share | Delete |
| --- | --- | --- | --- | --- | --- |
| owner | yes | yes | yes | yes | yes |
| editor | yes | yes | yes | | |
| runner | yes | yes | | | |
| viewer | yes | | | | |

`ExecutionLimits` stores an optional runs-per-day number per workflow. It is
checked before a run is queued; 0 means no limit.

### Variables and credentials

`{{env.API_URL}}` works in any node setting. A normal value is in
`settings/environment.json`. A secret is in its own encrypted record and is shown
as `••••`. The queue gives every run the real values under `env`, so a code step
can read `items["env"]`. The editor does the same for a manual run.

### Schedule calendar

`app/automation/platform/calendar.py` reads each `schedule` node and gives the
next starts for a range of days. It uses `app/services/run_schedule.py`, so a time
on the calendar is a time the runner will use. A paused workflow is marked with
`○`.

### Code

| File | Job |
| --- | --- |
| `app/automation/platform/templates.py` | the templates and `build` |
| `app/automation/platform/transfer.py` | bundles, import, export, duplicate |
| `app/automation/platform/versions.py` | `VersionStore` |
| `app/automation/platform/access.py` | `AccessStore`, `ExecutionLimits`, activation |
| `app/automation/platform/environment.py` | variables and secrets |
| `app/automation/platform/calendar.py` | schedule occurrences |
| `app/automation/platform/service.py` | `WorkflowPlatform`, the front door |
| `app/ui/pages/library.py` | the Library screen |

## Integration development kit

See `docs/integration-sdk.md`. A developer adds one folder with `manifest.json`
and `plugin.py`; `python -m app.automation.sdk check <folder>` tests it.
