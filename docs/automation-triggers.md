# Workflows that start by themselves

OfficeMind now runs like Activepieces or n8n: a workflow with a **trigger** and the
status **active** starts when its event happens. Nobody has to press Run.

```
TRIGGER LISTENERS          EVENT DISPATCHER              QUEUE + WORKERS
webhook server       ─┐
mailbox reader        │    one door:  save the event      SQLite queue
database poller       ├──► once, find the active    ────► background workers
folder watcher        │    workflows, queue one          execute the nodes
clock (schedules)    ─┘    run for each
```

Triggers and execution are separate systems. A listener only detects an event and
gives a small record to the dispatcher. The dispatcher saves it, refuses duplicates,
and puts a run on the queue. Workers execute the workflow. A slow workflow therefore
never holds an HTTP request or blocks the next email.

## The pieces

| Module | What it does |
| --- | --- |
| `app/automation/listeners/registry.py` | Reads every `.flow` file and lists its triggers. Knows which workflow wants a path, a sender, a table or a folder. |
| `app/automation/listeners/dispatcher.py` | The one door for events. Saves the event, refuses a duplicate key, queues one run per matching workflow. |
| `app/automation/listeners/webhooks.py` | The HTTP server. Answers `POST /hooks/...` with the run id at once. |
| `app/automation/listeners/mail.py` | Reads the project mailbox and applies the sender, subject and attachment filters. |
| `app/automation/listeners/database.py` | Change detection with a saved cursor for SQLite, PostgreSQL and MySQL. |
| `app/automation/listeners/files.py` | Folder watching: new, changed and deleted files. |
| `app/automation/listeners/service.py` | Starts every listener, the clock and the workers, and reports health. |
| `app/automation/runtime/store.py` | New tables: `events`, `cursors`, `subscriptions`; every run keeps its `event_id`. |

## Workflow states

| State | Listens? | Meaning |
| --- | --- | --- |
| `draft` | no | Just saved. A workflow never starts by itself while it is a draft. |
| `active` | yes | Its triggers are registered and events start it. |
| `running` | yes | Same as active, while a run is going. |
| `paused` | no | Keeps its trigger settings, starts nothing. |
| `failed` | no | Something must be fixed first. |

Saving a workflow does **not** activate it. The Active switch in the builder sets
`active` or `paused`, and the listeners re-read the workflows at once.

On start the service rebuilds every subscription from the saved files, so a restart
restores exactly the workflows that were active.

## Trigger settings

### Webhook

| Setting | Meaning |
| --- | --- |
| Path | For example `/hooks/orders`. The node address `/hooks/<node id>` also works. |
| Methods | `POST`, `GET`, `PUT`, `PATCH`, `DELETE`. |
| Secret | When set, the caller must send `X-Webhook-Token` (or `?token=`). |

```
POST http://127.0.0.1:8766/hooks/orders
X-Webhook-Token: s3cret
X-Event-Id: 12345          (optional: a retry with the same id starts nothing)

{"order_id": 102, "amount": 50000}

202 {"ok": true, "run_id": "run_...", "event_id": "ev_...", "matched": 1}
```

Answers: `202` queued, `200` duplicate, `400` bad JSON, `401` wrong token,
`404` no active workflow on the path, `405` method not allowed, `413` body too large.

The workflow starts with the request body as its input, plus `{{trigger}}` with the
path, method, event id and time.

### Email

Filters: mailbox folder, **From contains**, **Subject contains**, **Only with an
attachment**. Each message is used once (its `Message-ID` is saved). The message is
`{{mail}}` (a list of one) and `{{message}}`.

`listeners/mail.py` also offers `idle()`: IMAP IDLE when the server supports it, and
polling every 60 seconds as the fallback, which works with every provider.

### Database

| Setting | Meaning |
| --- | --- |
| Database | A file inside the project, or `postgresql://...` / `mysql://...`. |
| Table to watch | The table whose rows start the workflow. |
| Start when | New row, Updated row, New or updated row, Deleted row, Column changes. |
| Key column | Usually `id`. |
| Changed-time column | For updates, for example `updated_at`. |
| Only rows that match | An optional SQL condition, for example `status = 'pending'`. |
| Check every | Seconds between checks (default 30). |

The listener keeps a cursor: the highest key, the last changed time, or the set of
keys. The first check only remembers where the table is, so rows that were there
before the workflow started are never processed. A restart continues from the saved
cursor. The row arrives as `{{row}}`, all rows of the event as `{{rows}}`.

SQLite needs nothing extra. PostgreSQL needs `pip install psycopg`, MySQL needs
`pip install pymysql`; without the driver the listener reports one sentence and the
other triggers keep running.

### File

Settings: folder, pattern (`*.pdf`), and New file / Changed file / New or changed
file / Deleted file. The first check only remembers the folder. The file arrives as
`{{file}}` (full path), `{{name}}` and `{{files}}`. Only names, sizes and times are
stored, never the content.

### Schedule

Every mode of the schedule trigger works: every N minutes or hours, daily, weekly,
monthly and five-part cron, with a time zone, a start date and an end date. A paused
workflow keeps its times but does not start.

## Duplicate protection

Every event has one unique key in the `events` table:

* webhook: `X-Event-Id`, otherwise a hash of the path and the body;
* email: the `Message-ID`;
* database: workflow, node, table and row key;
* file: workflow, node, event and file name;
* schedule: `workflow:node:YYYY-MM-DDTHH:MM`.

The database refuses a second row with the same key, so a retried request, a poller
that reads the same row twice and a double clock tick all cost one run, not two.

## Monitoring

The Executions screen now has a **Triggers** list: every trigger of every workflow
with `●` for listening and `○` for paused, and the webhook address.

`AutomationService.status()` returns the same data as one record:

```python
{"running": True, "started": "...",
 "webhooks": {"running": True, "address": "http://127.0.0.1:8766/", "routes": [...]},
 "listeners": [{"flow": "...", "kind": "webhook", "key": "/hooks/orders",
                "status": "active", "detail": "POST /hooks/orders"}],
 "counts": {"triggers": 4, "active": 3, "paused": 1, "webhook": 1, ...},
 "queue": {"queued": 0, "running": 1, "success": 12, "error": 1, "total": 14},
 "events": {"queued": 9, "unmatched": 1, "total": 10},
 "workers": 2, "last_error": ""}
```

`AutomationService.recent_events(20)` shows the last events with their payload and
the run they started. Every run keeps its `event_id`, so the run history and the
event history point at each other.

## Running without the editor

For a server or a Raspberry Pi:

```
python -m app.automation.listeners /path/to/workspace --port 8766
```

The workspace password comes from `OFFICEMIND_PASSWORD` or a prompt. `--once` makes
one round and exits (useful for cron). `--status` prints the status and exits.

A systemd unit keeps it running from boot:

```
[Service]
ExecStart=/usr/bin/python3 -m app.automation.listeners /home/pi/OfficeMind/FDH
Restart=always
```

## Limits to know

* One process runs the listeners. SQLite WAL is a good local queue, but several
  OfficeMind servers must not share one database file over a network drive. Use
  PostgreSQL for that.
* A webhook binds the address you give. `127.0.0.1` keeps it private; use `0.0.0.0`
  behind HTTPS, a reverse proxy or a tunnel.
* PostgreSQL and MySQL change detection needs its driver, as noted above.
* File watching polls the folder; it does not use the operating system's change
  notifications, so a very large folder is read at the chosen interval.

## Tests

`tests/automation/test_phase8.py` covers the registry, activation, the dispatcher,
duplicate refusal, the webhook server over real HTTP, database cursors for new,
changed and deleted rows, folder changes, mail filters, and the service status.
