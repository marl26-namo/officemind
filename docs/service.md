# The OfficeMind Service

The service runs the engine with no window open. A schedule, an approval
answer, a timeout and the online sync keep working after you close the window
and after a reboot.

```
Window (PySide6)  --local API, 127.0.0.1 + token-->  OfficeMind Service (no Qt)
                                                        ticks, workers, approvals,
                                                        answer page, online sync
```

The window still works alone. If the service is not running, the window starts
the engine itself, as before.

## Start it

```
python service_main.py --workspace "C:/path/to/Project"
```

The first time, save the project password for the service. Windows DPAPI locks
it to your Windows account:

```
python service_main.py --workspace "C:/path/to/Project" --save-key --password "your password"
python service_main.py --workspace "C:/path/to/Project"
```

You can also pass `--password` or set `OFFICEMIND_WORKSPACE_PASSWORD`.

| Command | What it does |
| --- | --- |
| `--status` | Print the pid, port, last tick and waiting approvals. |
| `--stop` | Ask the service to stop. |
| `--forget-key` | Remove the saved password. |
| `--port 8790` | Use another port (default 8790). |
| `--interval 20` | Seconds between two ticks. |
| `--log FILE` | Write the log somewhere else (default `settings/service.log`). |

The log rotates at 1 MB, with 5 old files.

## One writer

The service owns the approvals and the queue. `settings/service.lock` holds its
pid and port. A second service on the same project refuses to start. When a
service answers, the window does not start its own queue, listeners or answer
page, so the same work cannot run twice.

## The local API

Every route except `/api/health` needs the token from `settings/service_token`:

```
Authorization: Bearer <token>
```

| Method and path | What it does |
| --- | --- |
| `GET /api/status` | Pid, port, ticks, last tick, waiting approvals, workers. |
| `GET /api/approvals` | The waiting approvals. |
| `POST /api/approvals/decide` | `{"id": "ap_...", "approve": true, "comment": "..."}` |
| `POST /api/runs` | `{"flow_id": "flow_..."}` starts a run. |
| `POST /api/runs/cancel` | `{"run_id": "run_..."}` asks a run to stop. |
| `POST /api/tick` | One tick now. |
| `POST /api/sync` | Send and read the online approvals table. |
| `POST /api/shutdown` | Stop the service. |

The client is `app/services/service_api.py` (`ServiceClient`,
`running_service`).

## Still open

- Install as an operating-system service: Windows service (or Task Scheduler),
  launchd on macOS, systemd on Linux, with restart and install/start/stop/status.
- Commands in the window to start the service and to show its live status.
- Resume as a job keyed by the approval id, so a crash cannot repeat it.
- A key store for macOS and Linux.
- Phase 2: the hosted gateway as the main approver path, document-bound
  approvals, the staff directory, backups, alerts and migrations.
