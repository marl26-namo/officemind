# Workflow nodes (Phase 2)

OfficeMind is a workflow platform. Each node is one small class with one standard
interface, so the engine never needs a change to run a new kind of step.

* Nodes are grouped in five categories in the canvas picker: **Triggers**,
  **Actions**, **Logic**, **Data transformation** and **AI**.
* Every node declares its input and output names, its settings, and its help text
  in `app/automation/nodes/catalog.py`.
* Every node uses the same form machinery, so its settings panel, its help page and
  its run record always match its definition.

## Using a node

1. Open a workflow, then click **+** on the canvas (or the small **+** beside a node).
2. Pick a node from its category. It is added and connected to the step you came from.
3. Fill in the settings on the right. Missing settings are listed at the bottom.
4. Click **Test this step** to run only that step with sample data. A test is a dry
   run by default: it sends no request, writes no file and calls no AI provider.
5. Click **Run workflow** to run the whole flow. Each node shows its status on the
   canvas: green for success, red for error, yellow while running.

Every run record has one entry per node with `node_id`, `type`, `input`, `output`,
`status`, `note`, `port` and `duration_ms`. The same shape is used by the run history,
the log strip and the test button.

## Error handling

Every node has the same two error settings:

* **Stop the workflow** (default): an error ends the run with status `error`.
* **Continue with fallback**: the run goes on. The failed node keeps status `error`,
  and the values under **Fallback values** become the input of the next step.
* **Retries**: the engine tries the step again (0 to 5 times) before it reports the
  error.

Use the **Error handling** node to set fallback values in one place, or put the
fallback values on the step that may fail.

## Triggers

| Node | Input | Output | Notes |
| --- | --- | --- | --- |
| Manual trigger | sample fields | the sample fields | A person presses Run. |
| Schedule | — | the run starts | Every N minutes/hours, daily, weekly, monthly or cron. |
| Webhook | HTTP request | the request body | Set the path, methods and optional signing secret. |
| Email trigger | project mailbox | `mail` | Reads the mailbox from Settings → Channels. Test runs only read. |
| Database event trigger | `data/officemind.db` or another project file | `rows`, `row_count` | Runs one read-only SELECT. No rows means the run is skipped. |

**Email trigger** settings: folder, only unread, mark as read, how many, save as.
**Database event trigger** settings: database file, SELECT query, maximum rows, save as.

## Actions

| Node | Input | Output | Notes |
| --- | --- | --- | --- |
| HTTP Request | built request | `last`, `save_as` | Method, URL, auth, query, headers, body, retries. |
| Send email | rendered message | `mail_result` | Uses the project mailbox; attaches the files the run made. |
| Read mailbox | — | `mail` | Reads the project mailbox folder. |
| Step | `instruction` | the step text | A plain office step in words, done by the agent. |
| Word document | — | `document` | Create, read, replace text or copy a .docx file. |
| PDF document | — | `document` | Create, read, add a page or copy a .pdf file. |
| Excel sheet | — | `sheet` | Create, read, append, update cells or copy a .xlsx file. |
| Database | API URL | `database` | The approval API address and key. |

## Logic

| Node | Input | Output | Ports / notes |
| --- | --- | --- | --- |
| If / Else | `left`, `right` values | — | `true` and `false`. |
| Switch | `value`, cases | `value`, `matched` | `case 1`, `case 2`, `else`. Compares text. |
| Merge | every branch | `items` | Append lists, merge fields or keep the first value. |
| Filter | list in `source` | `items` | Keeps the items that match the conditions. |
| Loop / Iterate | list in `source` | `items` | Applies the listed field changes to each item. |
| Wait / Delay | — | — | 0 to 300 seconds. A test run does not wait. |
| Compare | two values | `comparison`, `left`, `right` | Uses the same operators as If/Else. |
| Stop workflow | — | — | Ends the run as success or error. |
| Error handling | — | fallback fields | Sets safe values after a failed step. |
| Wait for approval | approver agents | `approval`, `approval_id` | Pauses the run; status `waiting`. |

**Loop limits:** the default maximum is 1000 items. Use a Code step for a loop with
complex logic. A graph loop (a connection back to an earlier node) is still refused
before the run, as in Phase 1.

## Data transformation

| Node | Input | Output | Notes |
| --- | --- | --- | --- |
| Set variables | `{{field}}` values | one key per variable | Numbers, true/false and JSON keep their type. |
| Edit fields | `{{field}}` values | one key per field | Choose text, number, boolean or JSON. |
| Map data | list or object | `mapped` | Rename fields; optionally keep the other fields. |
| Convert JSON | text or data | `data` | JSON text to data, or data to JSON text. |
| Aggregate | list | `summary` | Count, sum, average, min, max, collect, unique or join. |
| Split data | list or text | `items` | Chunks, text by separator, or list by field. |
| Date and time | date | `date` | Format, now, add time, difference, or one part. |
| Text processing | text | `text` | Case, trim, replace, regex extract, split, join, length, slug. |
| Code | `items` | returned value | Python with a small set of built-in functions. |

**Date formats** use Python patterns: `%Y` year, `%m` month, `%d` day, `%H` hour,
`%M` minute. Input may be an ISO date (`2026-12-11`) or `dd/mm/yyyy`.

## AI

The AI nodes use the AI provider you added under Integrations. A test run never calls
the provider; the step is reported as `skipped`.

| Node | Input | Output | Notes |
| --- | --- | --- | --- |
| AI Agent | instruction, tools | `agent_result` | The full agent with tools. |
| AI text generation | prompt | `answer` | One prompt, one text answer. |
| Information extraction | text, field names | `extracted` | The AI answers with JSON; the answer is checked. |
| Classification | text, categories | `classification` | The answer must be one of your categories. |
| Summarization | text, length | `summary` | Short, medium or detailed summary. |

## Adding a node

1. Write one class with `type`, `profile`, `category` and `execute` in
   `app/automation/nodes/<category>/`.
2. Add one `NodeSpec` record in `app/automation/nodes/catalog.py` with the title,
   inputs, outputs, fields and help.
3. Add the class to `BUILT_IN_NODES` in `nodes/registry.py` and one entry in
   `app/data/integrations.py` so it appears in the picker.

The settings panel and the help page are made from the record, so no UI code is
needed for a standard node.
