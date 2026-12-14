# OfficeMind (PySide6)

Professional desktop automation and AI assistant built with PySide6. Organisation colours, built-in vector icons.
The AI Agents page is an admin console for staff agents: add your employees (position, email,
phone, who they report to), create an agent for a position such as Secretary, and the agent
answers that employee by email or WhatsApp and runs its own workflows (leave, forwarding
messages, document and transaction approvals, or custom ones) through the organisation
structure. See "Staff agents" below. The AI
assistant and agents use AI providers that you add yourself (Claude, ChatGPT/OpenAI, Groq, Gemini, Ollama or any compatible API). Each organisation
lives in its own encrypted workspace folder (see "Workspace folder" below).

```
officemind_ai/
├── main.py
├── requirements.txt
├── OfficeMindAI.iss          # Inno Setup installer definition
├── OfficeMindAI.spec         # PyInstaller build
├── assets/
│   ├── officemind.svg        # logo / app, window and taskbar icon
│   ├── officemind.ico        # Windows executable icon
│   ├── auth/automation.svg   # sign-in illustration (editable vector)
│   ├── ui/                   # small UI images used by the stylesheet
│   ├── filetypes/            # .flow and .omb file icons (logo), made by tools/make_filetype_icons.py
│   └── brands/               # optional official SVG logos, see README inside
└── app/
    ├── data/                 # static integration catalogs and sample content
    ├── automation/           # workflow engine: graph, validator, executor, runs, nodes
    ├── services/             # workspace, flows, backup, AI, credentials, integrations
    └── ui/
        ├── theme.py          # colour tokens and the global stylesheet
        ├── icons.py          # built-in vector icon set
        ├── widgets.py        # general themed widgets (cards, badges, charts ...)
        ├── components/       # shared pieces of the sign-in / setup screens
        │   ├── auth_frame.py #   split card with the logo as form background
        │   ├── art.py        #   automation illustration panel
        │   ├── fields.py     #   icon fields, password reveal, select boxes
        │   ├── choice.py     #   selectable cards and app tiles
        │   └── controls.py   #   buttons, password strength meter
        ├── auth/             # login and registration pages + validation
        ├── onboarding/       # OnboardingWindow and the setup wizard
        │   ├── window.py     #   sign in / register, then the wizard
        │   ├── wizard.py     #   card, tabs, progress bar, Previous / Next
        │   ├── sidebar.py    #   numbered stepper
        │   └── steps/        #   workspace, details, apps, ai_model, review
        ├── main_window.py    # dashboard shell
        ├── canvas.py         # workflow canvas
        └── pages/            # dashboard, assistant, settings and other screens
tests/
├── ai/
├── integrations/             # integration types, validation, storage, node catalog
├── ui/                       # sign-in, setup wizard, sidebar, logs
├── workspace/                # workspace folder, encryption, .flow files, backup and restore
└── workflows/
tools/make_filetype_icons.py  # redraws the .flow / .omb icons from the logo
```

## Workflow engine

Workflows run on the engine in `app/automation/`. The engine is separate from AI: a
workflow with no AI model runs the same way. Every node has one interface (input,
operation, output), and the run record gives a status for every node. A workflow is
checked before it runs, each node runs in a safe order, and a run can be stopped.

New node kinds are added as one small class; the engine does not change. See
`docs/workflow-engine-phase1.md` for the structure and examples,
`docs/workflow-nodes.md` for every node, its input and output, its settings and its
error behaviour, `docs/workflow-engine-phase4-5.md` for loops, branches,
expressions, sub-workflows and background workers, and
`docs/workflow-monitoring-platform.md` for the Executions screen, templates,
versions, team access, variables and the schedule calendar. Developers who add an
integration of their own start with `docs/integration-sdk.md`.

### Workflows that start by themselves

A workflow with a trigger and the status **active** starts when its event happens:
a webhook request, new mail, a new or changed database row, a new file in a folder,
or a due clock time. Nobody presses Run. Saving a workflow does not start it; the
Active switch does. Duplicate events are refused, so a retried request or a restart
never repeats old work. The listeners and the queue are separate: the HTTP request
is answered at once and a background worker runs the workflow. Run the service
without the editor with `python -m app.automation.listeners <workspace>`. See
`docs/automation-triggers.md` for the settings, the states, the monitoring record
and the server setup.

**Workers, as in Activepieces.** One durable queue in SQLite, several worker
threads that claim jobs, a lease per job, retries with backoff, recovery after a
crash, and one run status for every step. Two things are new: each worker
registers and sends a heartbeat, so `AutomationService.status()` lists every worker
with its online state and live job count (the **Workers** card on the Executions
page shows it: worker name, online mark, running jobs and last beat); and a run
that passes its time limit stops with the status `timeout` instead of running
forever (300 seconds by default, `timeout=` on `ExecutionManager`).

### Node system

Nodes are grouped in five categories in the canvas picker: Triggers, Actions, Logic,
Data transformation and AI. Each node has its own settings panel, a definition of
its input and output, an About page with help, a **Test this step** button, error
reporting, and its status on the canvas during a run. Common workflows need no
code: branch, merge, filter, loop, wait, compare, stop and fall back, then change
data with variables, fields, maps, JSON, aggregates, splits, dates and text. AI
steps (text, extraction, classification, summary) use the AI provider integrations.

The graph engine still refuses a connection back to an earlier node. The Loop /
Iterate node repeats work inside one step with a limit, which covers ordinary list
work without a graph loop.

### Integrations

Apps run through one integration framework in `app/automation/integrations/`: a
registry finds an app and its actions, the connection manager loads the saved
sign-in, and the executor checks the inputs, signs in, refreshes an expired token,
applies a timeout and retries busy answers. The first apps are Gmail, Google Sheets,
Google Calendar, Google Drive, WhatsApp, Telegram, PostgreSQL, MySQL, REST API,
Airtel Money and TNM Mpamba.

Adding an app means one provider module; the workflow engine and canvas do not
change. See `docs/integrations.md` for the interface and the steps to add one.

## Workspace folder

When someone enters an organisation (or workspace) name in setup, OfficeMind creates a folder
with that name and a fixed structure. Everything the organisation owns is inside it, so one
folder is all that has to be backed up or moved:

```
FDH/
├── workspace.json     name, id, and the password-wrapped encryption key (no secrets in the clear)
├── workflows/         approval.flow, request.flow, purchase.flow ...
├── agents/            staff and AI-agent data
├── integrations/      connections, including database connection details
├── documents/  templates/  approvals/  audit/  settings/
└── backups/           backups made inside the app (not included in a backup)
```

- **Where**: `Documents/OfficeMind/<name>` by default; "Change location" in setup moves it.
- **Password**: set in setup (Security tab). A random 256-bit key encrypts every private file
  with AES-256-GCM; the key is stored wrapped by a scrypt-derived key from the password.
  Changing the password (Settings -> Workspace & Backup) re-wraps the key; nothing is
  rewritten. A lost password cannot be recovered.
- **`.flow` files** (`app/services/flows.py`): saving a workflow writes `workflows/<name>.flow`,
  named from the workflow name. It is JSON, encrypted on disk, holding the nodes (id, type,
  position), the connections (each node also lists what is connected into and out of it),
  status, run counts and the ids it belongs to: `organisation_id`, `agent_id`, `employee_id`,
  plus a readable snapshot of the agent. Agents and staff will come from the online database
  later; the ids are what link a flow to them. Steps whose integration is not available are
  kept in the file and come back when it is added again.
- **Backup** (`.omb`, `app/services/backup.py`): Settings -> Workspace & Backup. One encrypted
  file with the whole folder, database connections included, so restoring reconnects the
  organisation. Restore from the setup screen ("Restore from a backup" under the name field)
  or from Settings: choose the file, enter the password, done. Automatic daily or weekly
  backups go to `backups/` while the app is open.
- **Open later**: "Open an existing workspace" under the name field, or double-click a `.flow`
  or `.omb` file.
- **File icons**: `.flow` and `.omb` show the OfficeMind logo. The installer registers them;
  the installed app also registers them for the current user on first run.
- Staff data in `agents/agents.db` is not yet encrypted at rest (it moves to the online
  database). Channel secrets (SMTP, WhatsApp) stay in Windows Credential Manager and are not
  part of a backup; enter them again on a new computer.
- Tests: `python -m unittest discover tests/workspace`

## Staff agents

Everything lives in `app/agents/` (plain Python, no Qt, so it can run headless on the central
workstation) with the admin UI in `app/ui/pages/agents.py`.

- **Directory**: employees with position, department, email, phone, preferred channel and manager.
  Reporting lines drive approvals; loops and duplicate contacts are rejected.
- **One agent per employee**, linked to that person's email and phone. A message is accepted only
  if the verified sender address/number belongs to an employee; strangers get no reply.
- **Workflows** are JSON per agent, seeded from a role template (Secretary, HR, Finance, Manager,
  Operations, Designer, custom) and editable in the UI. Steps: `collect`, `check_balance`,
  `approve`, `notify`, `forward`, `record`. Approvers: `manager:N`, `role:Name`, `employee:ID`,
  `requester`, `top`. An approve step can be conditional (`when` amount/days, optionally per currency).
  Approvers who are on approved leave are skipped up the chain. Custom workflows trigger on keywords.
- **Approvals by reply**: approvers receive "Approval needed (LV-12)..." and reply `APPROVE LV-12`
  or `REJECT LV-12 reason` (a bare `yes` works when only one request is waiting). The admin can
  also decide, cancel or retry from the page; overrides are audited.
- **Channels** (Settings -> Channels): one mailbox sets up SMTP out and IMAP in (mail must
  pass SPF/DKIM by default), plus WhatsApp Cloud API with signed webhooks. Pick a mail service
  (Gmail, Google Workspace, Outlook / Microsoft 365, Yahoo, iCloud, Zoho, Fastmail, Proton Bridge)
  and the servers, ports and security fill in; any other host can be typed by hand. IMAP works over
  SSL (port 993) or STARTTLS (port 143). A complete mailbox becomes a workflow node named
  after the mail service (for example Gmail); a ready WhatsApp number becomes a WhatsApp node.
- **Channel secrets stay in the project.** Passwords and tokens are sealed with the project key in
  `credentials/channels.json`, so a `.omb` backup carries them and a restored project keeps working.
  A Windows Credential Manager entry or `OFFICEMIND_*` environment variable is still read when a
  value is missing (older setups), and is used when no project is open.
- **Skills in the AI Assistant.** The left panel lists 28 ready prompts in fives
  groups (Write, Communicate, Analyse, Plan, Automate). A click puts the prompt in
  the composer. See `docs/assistant-skills.md`.
- **An online approvals database on Vercel.** The Next.js project in `web/` runs
  on Vercel with a Postgres database. The workflow admin defines the approval
  table here (name and columns), pushes it to the web API once, and the app then
  only checks that online table. When an approval email goes out, the approver
  opens the link, presses the confirm button, and the online table gets the answer.
  A link scanner that only opens the page changes nothing. The **Approvals** page
  has an **Online database** card with **Push table**, **Check online** and
  **Sync online**; `app/services/approval_sync.py` keeps a local copy in
  `settings/approvals_offline.sqlite`. See `docs/approvals-online.md`.
- **One approvals table for every agent**, set on the **Database** node of a workflow. Tick
  *Write the approval requests and decisions to this database*, pick the database type
  (SQLite, PostgreSQL, MySQL, Google Sheets or a CSV file) and paste the connection address,
  for example `postgresql://user:password@server:5432/database` or `data/approvals.db`.
  A local file and an online server both work. OfficeMind makes the table and its columns
  when they are missing. Each request and each decision is written there. A decision made in
  the database is read back at the next tick, and every decision is emailed back to the agent
  mailbox. PostgreSQL needs `psycopg2-binary`; MySQL needs `PyMySQL`
  (both in `requirements.txt`). The Channels page holds only email and messaging now.
- **Gmail**: turn on 2-Step Verification, make an App password, and use that 16-letter password for
  SMTP and IMAP. The normal Google password does not work.
- The webhook binds to 127.0.0.1; put HTTPS in front of it for Meta.
  WhatsApp only allows free-form replies within 24 hours of a person's last message.
- **Run headless**: `python -m app.agents.runtime path/to/agents.db`
- Tests: `python -m unittest discover tests/agents`

## Integrations and workflow nodes

There is one place for everything you connect: the **Integrations** page (`app/ui/pages/marketplace.py`,
plug icon in the sidebar).

- **Online apps**: Gmail, Google Drive, Google Sheets, Google Calendar, Outlook Email, GitHub and
  Booking.com are cards you **Add** or **Remove**. MCP servers live in the same "Online apps" group.
- **Add menu**: *Add MCP server* and *Add custom integration*.
- **Custom integrations** (`integration_dialog.py`): *Name* is a plain text box and the only
  drop-down is the **type**. Each type shows only its own settings, defined in `INTEGRATION_TYPES`
  (`app/services/integrations.py`): MCP server, REST API, Webhook, OAuth app, Database, Mobile money
  and Online banking. MCP servers use the plug icon.
- **Workflow nodes**: everything added is published to the node catalog (`sync_catalog`) and appears
  in the workflow picker, one row per action. An incoming Webhook is a trigger. Removing an
  integration removes its nodes from the canvas.
- **Step node** (*Step*, key `task`): one office step in plain words, for work with no system
  behind it, such as "Check the calendar" or "Print the minutes". The agent does it and the run
  records it. A flow the AI chat builds never uses it: every statement with no integrated system
  or node goes into the AI agent's **routines** (and its `instruction`), and the agent does that
  work itself when the flow runs. So a real office routine needs no node for each step.
- **The AI workflow chat knows the whole system**: what OfficeMind is for, how a person builds a
  flow on the canvas, that one workflow is one kind of work, and that an employee may own many
  workflows. It knows the usual secretary day as a worked example, and it always puts the agent
  step first, right after the trigger. You still connect endpoint addresses, keys and accounts.
- `app/ui/integration_hub.py` is shared by the Integrations page and the builder.
- Addresses in `ONLINE_PLUGINS` (`app/data/integrations.py`) are placeholders; replace them with real
  server URLs. Settings are stored encrypted in the workspace folder (`integrations/`), so a
  backup carries them.
- Tests: `python -m unittest discover tests/integrations`

### Pieces (the Activepieces design, in Python)

Every app is now built from the same parts Activepieces uses, in plain Python under
`app/pieces/`: a **piece** holds a **sign-in** (none, secret text, basic, custom or
OAuth2), its **actions** (with typed inputs) and its **triggers**. One file in
`app/pieces/library/` adds an app; the engine, the canvas and the connections page do
not change. The existing integrations keep working: `app/pieces/bridge.py` gives every
piece the same interface the engine already uses.

The native pieces are **MCP Client** (start a session, list the tools, call a tool on any
remote MCP server, using a saved MCP server connection), **MCP Server** (the tool-call
trigger and the reply action), **Slack** (send a message, list channels), **GitHub**
(create, comment on and list issues) and **Notion** (create a page, query a database,
search). Each app keeps its token in a saved connection of its own type (Slack, GitHub or
Notion). See `docs/pieces.md` for the design and the steps to add one.
Tests: `python -m unittest discover tests/pieces`.

### Test connections (sidebar: Connect → Test connections)

The Email tab is gone. In its place, **Test connections** (`app/ui/pages/integration_tests.py`)
checks a saved integration before a workflow uses it:

- Pick a saved integration: PayChangu, Airtel Money, TNM Mpamba, a bank, IFMIS, Sage Intacct,
  Sage Pastel, QuickBooks, Xero, an MCP server, a database, an AI provider or any custom one.
- Pick a test: collect a payment, check a payment status, read a balance, sign in for a token,
  list transactions, list MCP tools, list models, ask the AI, reach a database server, send a
  message or a webhook event, or send your own request.

**Sage Intacct (XML API).** The type **Sage Intacct** sends the XML functions of the legacy
web services to `https://api.intacct.com/ia/xml/xmlgw.phtml`: **Test sign-in** sends
`getAPISession`, **Read one record** sends `<read>`, **Run a query** sends `<query>`, and
**Send any XML function** wraps the XML you paste inside `<function>`, so `create`, `update`,
`delete`, `lookup` and every object-specific function work. Settings: company ID, user ID,
password, sender ID and sender password. Sage answers an error with HTTP 200, so the test
reads the body and fails on `<errormessage>` with its description.

**Google Sheets (one sign-in, no copied token).** The type **Google Sheets** keeps the
spreadsheet link or ID, a Google desktop client ID and secret, and the tokens from its
**Sign in with Google** button (`app/services/google_sign_in.py`,
`app/ui/google_sign_in_dialog.py`). The button opens Google's consent page in the browser,
receives the answer on `http://127.0.0.1:<port>/` and saves the access token and the refresh
token on the integration. Tests: **Read a range** (`values`), **Add a row** (`:append`) and
**List the tabs** (`fields=sheets.properties`). Each test asks Google for a fresh access
token when a refresh token is saved, with the scope
`https://www.googleapis.com/auth/spreadsheets`. The Test connections page shows the same
sign-in button for this type, so an expired token is renewed with one click.

**Google Sheets through MCP.** Google now runs its own Sheets MCP server at
`https://sheetsmcp.googleapis.com/mcp/v1`. The preset **Google Sheets (MCP)** adds it as an
**MCP server** with OAuth and the scope `https://www.googleapis.com/auth/spreadsheets`; paste
your Google client ID and secret, press **Sign in with Google**, then test. A test starts an
MCP session (`initialize`, then `notifications/initialized`), repeats the session id from the
`Mcp-Session-Id` header, and reads JSON or server-sent events (see
`app/services/mcp.py`). Actions: **Start a session**, **List the tools** and **Call a tool**
(tool name plus JSON arguments, for example `get_values` with `{"spreadsheet_id": "…",
"range": "Sheet1!A1:D20"}`).
- Type your own inputs (amount, phone number, reference, query, prompt) and press **Run test**.
- Every step shows what OfficeMind sent and what the system answered (status, time, JSON).
  Nothing is added to a workflow until the test passes.
- **Add from a preset** fills in a ready-made address for the most used systems. Keys,
  merchant IDs and account numbers stay empty: enter your own.
- Tests stay off the UI thread, so a slow system does not freeze the window. `run_test`
  (`app/services/integration_tests.py`) takes a transport, so the steps can be tested without
  a live system.
- Tests: `python -m unittest discover tests/integrations`, `tests/ui/test_integration_tests_page.py`

### Tools (sidebar: Connect → Tools)

What the AI Assistant may do on this computer (`app/ui/pages/tools_page.py`,
`app/services/ai_tools.py`, `app/services/tool_chat.py`). Five switches, all **off** until you
turn them on, and each project keeps its own set in `settings/tools.json` (so a backup
carries it):

- **Run commands** – run a command such as `python`, `pip` or `git`, and read the exit code
  and the output. It runs in the project's `documents` folder with a 60 s limit.
- **Create and edit files** – write, add to or read a text file.
- **Word documents** – make a `.docx` with a title, paragraphs and a table.
- **PDF documents** – make a `.pdf` the same way.
- **Excel spreadsheets** – make an `.xlsx` with headers and rows.

Files are saved in the project's `documents` folder, and a path from the AI can never leave
it. With a tool on, the chat asks the AI for JSON (`{"reply": ...}` or
`{"tool": ..., "arguments": ...}`), runs the tool, hands the result back and lets the AI
continue.

**The chat can use the connected apps.** With a saved connection (Slack, GitHub,
Notion, an MCP server or any other integration), the assistant gets one more tool,
`app`. Its prompt lists each saved connection and its actions, and a call is
`{"tool": "app", "arguments": {"app": "slack", "connection": "Work",
"action": "send_message", "inputs": {"channel": "#general", "text": "hello"}}}`.
The app runs the action through the same checks as a workflow step, and a key never
enters the prompt. This is the Activepieces idea: a piece's actions become the
agent's tools. The answer shows one short line per action, for example "Word documents: Saved
report.docx.". With every tool off, the chat answers as plain text. A line under the message
box says what the AI may use.

## Sign-in and project start

The app opens on a split **Sign in** screen: the form sits over a large, faint
OfficeMind logo and the automation illustration fills the other side.

Sign-in is a preview until the company authentication API is connected. The
entered email (or the name and email from registration) is remembered on this
computer, so the next launch skips the sign-in screen. **Sign out** on the
project screen forgets it.

After sign-in the app shows the **project list**, not the setup wizard:

- **Open** a project on this computer. Its own password unlocks it.
- **New project** asks for a name, a folder and a project password, creates the
  encrypted folder, and opens it.
- **Restore from backup** takes a `.omb` file and its password, restores the
  project, and opens it.
- **Change folder** chooses where projects are stored on this computer.

The project password is separate from the sign-in and cannot be recovered.

The old five-step setup wizard (`app/ui/onboarding/wizard.py`) is no longer on
the start path. Its files stay in the project for now.

Tests are grouped by application area.

## Run

```
pip install -r requirements.txt
python main.py
```

## Organisation branding (.ofms)

The default look is white. Open **Settings → Branding and Colours** to make the app
match your company:

- Set the organisation name. It shows next to the logo and in the title bar.
- Choose your logo (PNG, JPEG or WebP, up to 2 MB). It replaces the OfficeMind
  mark in the app and in the title bar.
- Set one **Company colour**. OfficeMind makes the whole palette from it: the
  accent, the panels with a light tint of the colour, the text and the canvas.
- Edit all 23 interface colours in six named groups: window and panels, lines,
  text, accent, status and workflow canvas. Each row has a swatch that opens the
  colour picker and a hex box. A change applies at once.

The branding is kept in one `.ofms` file (OfficeMind settings) at
`<project>/settings/branding.ofms`. The file is readable JSON, so it needs no
password. The `settings` folder is part of the project, so every `.omb` backup
also holds the branding. Use **Export .ofms** and **Import .ofms** to move the
look to another computer or project, and **Reset to OfficeMind** to go back to
the default look.

If the file is damaged, the app keeps the default look and still opens.

## Company authentication API

Sign-in is not connected to a server yet. When the company Python auth API is
ready, replace the body of the two handlers in
`app/ui/onboarding/window.py` (`_on_login` and `_on_registration`) with a call
to that API, and keep the returned session token in the operating system's
credential store. The project screen and the rest of the app do not change.

## AI providers

Nothing is preconfigured. Open **Integrations → Add custom integration → AI provider** and pick the
API style: *OpenAI-compatible* (OpenAI, Groq, OpenRouter, Mistral, DeepSeek, vLLM, LM Studio...),
*Anthropic Messages* (Claude), *Google Gemini* or *Ollama*. Enter the base URL, model name and API key.
Then choose that provider in the assistant, when creating an agent, or on an AI Agent workflow node.

## Responsive UI and text size

Text and layout adapt to the window and to the user:

- **Settings → Appearance → Text size** (Small / Default / Large / Extra large) scales every font in the
  app, including painted text on the canvas, charts and stepper. The choice is remembered.
- Text also adapts to the window width in steps (`app/ui/scale.py`): slightly smaller below 900 px,
  slightly larger above 1700 px. The stylesheet is rebuilt only when a breakpoint is crossed.
- Fixed-height rows (top bar, mail rows, tables, drop zone) and the sidebar width follow the text size via
  `theme.px()`, so enlarged text is not clipped. Use `theme.px(n)` instead of a literal for any new
  painted font or fixed height.
- Pages tighten their side margins when narrow (`app/ui/responsive.py`, `PageMargins`); the Documents
  stepper wraps into rows, secondary table columns hide, and the Agents inputs stack in one column.

The sidebar now follows the Activepieces placement: **Workspace** (Overview,
Workflows, Library), **Automation** (Executions, Action Centre), **Connect**
(Integrations, Test connections, Tools) and **AI Studio** (AI Assistant, AI Agents),
with **Settings** pinned at the bottom. The Settings page starts with the
workspace group (Branding and Colours, Connections, Approvals, Documents,
Workspace & Backup, Channels), then the person's preferences.
An AI agent can be assigned to a workflow; assignments are one-to-one, so
reassigning a workflow moves it from its previous agent.

## Integrations and document automation

OfficeMind uses local Python tooling for Word documents, Excel workbooks, PowerPoint presentations and PDFs. These document-generation capabilities run locally without controlling desktop Office applications. Install the Python libraries listed in `requirements.txt` and use the built-in document workflows.

The Connect area contains **Integrations**. A new project starts empty: add every service yourself as a custom integration (AI provider, Messaging channel such as WhatsApp/SMS/Telegram, Mobile money, Online banking, Database, REST API, Webhook, OAuth app, MCP server, or Custom). Every form also has an *Extra settings (JSON)* box for any additional fields your provider needs.

## Build a Windows installer

Install PyInstaller and Inno Setup. From the project root in Git Bash, first
build the application as a folder (not a one-file executable):

```
pip install pyinstaller
pyinstaller --noconfirm --clean OfficeMindAI.spec
```

Then compile the installer script from Git Bash:

```
"/c/Program Files (x86)/Inno Setup 6/ISCC.exe" OfficeMindAI.iss
```

The setup program is created at `dist\OfficeMind_Setup.exe`.
The `.iss` script installs the complete `dist\OfficeMind` folder, adds a
Start Menu shortcut, offers an optional desktop shortcut, and registers the `.flow`
and `.omb` file types with the OfficeMind icons. (It expects PyInstaller 6's `_internal`
folder; adjust the two icon paths in `[Registry]` for an older PyInstaller.)
In PowerShell, run `pyinstaller --noconfirm --clean OfficeMindAI.spec` and
`& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" OfficeMindAI.iss` to compile.

## Tips

- Settings → Branding and Colours sets the organisation look, including every interface colour
- Ctrl+K focuses search, Ctrl+B collapses the sidebar. The collapse button sits on the sidebar edge, so the logo stays clear when the bar is narrow
- **Mail steps**: *Send email* and *Read mailbox* are built-in nodes. They use the project's
  own mailbox (Settings → Channels), so a workflow — or the AI builder — can reply to a person
  and pick up new mail with no extra service and no API key. Placeholders work in both:
  `{{mail.0.from}}`, `{{name}}`. The **To** field is a list of the employee emails, with the
  position and department, and **Automatic** writes to the employee the agent works for.
  A workflow holds one send step and one read step; the AI builder never adds a second one.
  A test run sends nothing and marks nothing as read, but it does read the real inbox, so the
  log shows the messages.
- **Mail that arrives**: the service reads the sender address and acts only when it belongs to
  an employee with an enabled agent. Any other message, and any message that no workflow of
  that agent owns, is recorded in the audit log and left alone.
- **File and data nodes**: *Word document*, *PDF document*, *Excel sheet* and *Database* are
  built-in nodes. They create, read, update and copy files in the project's `documents`
  folder, and read, add, update or delete rows in a SQLite file in the project (for example
  `data/officemind.db`). A test run never writes a file or changes a row. An **AI Agent** step
  can also do the work itself with the tools turned on under Connect → Tools.
- **Build with AI** (Workflows page): the button opens the **AI Assistant** tab, with no extra
  window. One sentence is enough: "create a secretary workflow" or "build the daily office
  administration workflow". The AI reasons about the work, chooses the agent that fits it, the
  approver, the trigger and the steps, and writes a normal `.flow` file: the same node types,
  settings, columns and connections a person would make. It is saved as
  `workflows/<name>.flow`, so it appears in the Workflows list, and the canvas opens at once;
  when a system first has to be approved, that button opens it. **Open in builder** does the
  same. A chat message that asks for a workflow switches to this builder by itself, so the AI
  never makes a Word file instead. The plan is checked before it is saved, so an unknown step,
  approver or missing trigger is reported instead of saved. A word where a number belongs (for
  example "completed") is replaced with the normal setting, so the editor still opens. The AI
  provider picker lists every provider under Integrations, so one API key can serve many
  agents.
- **The chat shows its work.** While the AI plans, a card in the chat lists each step as it
  happens: the agent files it read (agents, the employees they work for, who reports to whom),
  what it is thinking, the plan it wrote, the node check, and the finished workflow. A chat
  with tools on also shows each file or command as the AI runs it. The card ends with **Done**,
  then the workflow card appears and the canvas opens. This is the same idea as a Claude
  answer that shows its steps.
- **The workflow build does not read the `templates` folder.** The plan follows your words and
  the app's own knowledge only. A file is used only when you attach it in the chat. The
  `templates` folder stays available for uploads and for approvals, but the builder never opens
  it on its own.
- **Scheduled workflows really run.** While the app is open, one background mail service
  checks the schedule trigger and the inbox every 20 seconds. A due workflow runs **live**: it
  reads the real mailbox and files and sends real email, once for each minute. The same minute
  never runs twice. An approval answer from the inbox continues the run on the next check.
- **The schedule time is picked, not typed.** The Times of day field now has a clock picker
  (hours and minutes) with an Add time button.
- **A document goes in the job folder of the agent's employee.** A file node with a plain name,
  for example `day-report.docx`, saves under `documents/secretary/` for the Secretary's agent,
  and `documents/director/` for the Director's agent. Before the first step, a live run makes
  `documents/<job>/`, `documents/<job>/reports/` and `documents/reports/`. The AI puts each
  file in the subfolder that fits it (`reports/`, `letters/`, `invoices/`, `forms/`) and the
  app makes that folder too.
- **The channels have a test.** Settings → Channels has **Send test email** (one email plus an
  IMAP login) and **Send test WhatsApp message** (one message). Each test tells you what
  worked and what failed. Save the settings before you test.
- **The email step attaches what the run made.** The Send email step attaches every document
  the run created from the job folder, unless you turn off **Attach the documents this run
  made**. A bare file name in Files to attach is also read from that job folder.
- **Approvals arrive by email or WhatsApp.** An approval step with **Notify through** set to
  Email or a messaging channel sends the request to the approver's employee with the attached
  document. **In app** also sends the email when the mailbox in Settings → Channels is ready,
  so the approver can answer from a phone. The email has **Approve** and **Reject** buttons
  that open the **Answer link** of the approval node (by default `http://127.0.0.1:8765`).
  The click writes the answer straight to the approvals table; the approver does not reply
  to the email. The address must reach the computer that runs OfficeMind, so a phone on the
  same network uses that computer's address, for example `http://192.168.1.20:8765`, and the
  app must stay open. A plain `APPROVE <id>` / `REJECT <id>` reply still works as a fallback.
  Every mail step uses the SMTP and IMAP settings from Settings → Channels, so no node keeps
  its own password.
- **The workflow continues after the decision.** The app reads the table, finds the approved
  request, and goes on from that step at once, for example it sends the email to the Director
  with the document still attached. A rejection follows the rejected branch, or stops there
  when the flow has none. A decision made in the database is read back at the next check.
- **The real staff email is used.** The approval request goes to the address in the project's
  staff list for the approver agent's employee, not to a sample address. The step note shows
  the addresses that were emailed, or the reason the mail did not go out. A reply by email is
  also matched to the approver by the sender's address.
- **The clock no longer stops on a time zone.** An approval that ran out of time compared a
  stored time that had a time zone with the local clock that had none. Both are now compared in
  the same form, so the schedule keeps running.
- **Saved chats.** Every chat is kept in the project (`settings/chats.json`, encrypted with the
  workspace) and listed under **RECENT**. **New chat** starts a fresh one. Click a chat to open
  it again, with its messages. Backup and restore bring the chats with the project.
- **The AI reads the agent files, with no agent picker.** There is no "agent that runs this
  workflow" selector. The AI reads the project's agents, the employee each agent works for,
  their department and manager, and decides who runs the work and who approves it. A project
  with no agent gets a red note and an **Open AI Agents** button instead, and nothing is
  created until an agent exists.
  - **Which agent approves.** When a step waits for approval, the AI names the approver; if it
    leaves it empty, the app uses the senior agent (manager, director, head or chief). Each
    agent asks the employee it works for. Nothing asks for a name or an email address: the
    addresses live on the AI Agents page, and an email step with no recipient uses the address
    of the employee the owning agent works for.
  - **Mail and other setup.** A mailbox that is not ready becomes a note in the chat, with the
    page that fixes it, instead of a question. The workflow is still made, so it is ready as a
    starting point after the agents and employees are added.
- Workflows page: "+" opens the node picker, drag from a node's right dot to connect, Delete removes, wheel zooms, middle-drag pans, "Run workflow" simulates a run
- Startup shows a brief YouTube-style red progress line and shimmering content placeholders
- The OfficeMind SVG logo is used for the app and its Windows taskbar/window icon

## AI operations layer (`app/ops`)

OfficeMind works across the systems an organisation already has. It does not keep its
own employees, suppliers, invoices, payments or payroll rows; IFMIS, Sage/Pastel, Excel,
email and shared drives stay the sources of truth.

- `connectors.py` declares connector kinds, capabilities, permissions and read/write
  limits. It also imports an existing integration as a governed connector: routing
  fields only, never its credential, and read access only until a write scope is granted.
- `actions.py` turns a request into a proposal (target system, record, operation, exact
  payload, context), then runs the stages separately: read, prepare, native authorize,
  execute, verify. A payload that changes after authorization is rejected.
- `runtime.py` connects the AI runtime to the connector catalog and the action engine.
  The AI returns a strict JSON plan; the plan is checked against the connector's
  declared operations before a proposal is made. A write stops and returns the native
  sign-in step; `finish()` records the system's reference and then executes.
- `sign.py` is the OfficeMindSign gateway. It does **not** keep employees, roles or an
  approval database, and it never decides an approval. It opens the integrated
  system's own sign-in or approval step and binds that system's reference to one
  operation and one payload hash. Expired, reused, changed or non-native answers are
  refused. Only the hash leaves the app; secrets are never sent.
- `policies.py` sets the local boundary: allowed and blocked operations, optional
  reasons, and whether a read needs native authorization. The integrated system owns
  the approval rules. The audit chain is tamper detectable, and the outbox retries
  unreachable systems. A queued write always needs a new native authorization.
- `store.py` keeps operational records only (`ops/` folders): connectors, policies,
  proposals, results, audit, sync counters, outbox and expiring drafts. There is no
  authorization or employee folder. Business-record folder names are refused.

`SimulatedNativeSystem` (also exported as `LocalSignBridge`), and any injected probe
or transport, are for tests and previews only. They are not production-ready. Point
`OfficeMindSignClient` at a real gateway service and `ConnectorRegistry(transport=...)`
at a real approved connector before use. No live IFMIS, Sage, Pastel, bank or portal
connection is verified in this project.

### The operations layer in the app

`app/services/ops_service.py` assembles the whole stack for the open workspace and
stores the mode in `settings/operations.json`. It has two modes, never mixed:

- **Simulation** (the default): a local transport answers calls and
  `SimulatedNativeSystem` stands in for the target system's sign-in. Every health
  check and approval says it is simulated. Use it to learn the flow; do not treat its
  output as evidence.
- **Live**: `OfficeMindSignClient` points at a gateway address and `HttpTransport`
  calls the saved connection of each HTTP API or MCP connector. Nothing is fabricated.

Where it appears:

- **Integrations → Connectors** (`app/ui/pages/connector_manager.py`): add a connector,
  choose its kind, set routing, tick the permissions it may use and its write limits,
  test its health, and edit or remove it. **Import integrations** registers the apps
  you already added on the Apps view, once each, read-only. **Gateway** chooses
  simulation or the live OfficeMindSign address.
- **Action Centre** (`app/ui/pages/action_centre.py`, Operations group): every proposal
  with its target system, record, exact payload and hash, authorization state,
  execution result and verification evidence. A write waits here for the native
  reference. In simulation a clearly labelled test button completes the native step;
  in live mode the employee opens the system's own approval page and pastes the
  reference that system returned. The page also retries queued operations, expires
  stale proposals and shows the audit rows for the selected operation.
- **AI Assistant**: with at least one connector, an instruction is planned as strict
  JSON, checked against the connector's declared operations and prepared. A read runs
  and is verified at once; a write stops for native authorization and links to the
  Action Centre. If the instruction is not a clear operation, it answers as normal
  chat. No assistant or UI path can approve or execute a write by itself.

Known gaps: there is no real OfficeMindSign gateway service in this project, no live
IFMIS, Sage, Pastel, bank, email or drive connection is verified, and the PyInstaller
Windows installer is untested here. Desktop and browser automation connectors are
declared but have no transport yet.

Tests: `python -m unittest discover tests/ops` and `python -m unittest discover tests/ui`
(the UI tests need PySide6 and an offscreen platform).
