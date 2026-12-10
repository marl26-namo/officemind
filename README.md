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
- **Channels** (Agents page -> Channels): SMTP out, IMAP in (mail must pass SPF/DKIM by default),
  WhatsApp Cloud API with signed webhooks. Secrets go to Windows Credential Manager or `OFFICEMIND_*`
  environment variables. The webhook binds to 127.0.0.1; put HTTPS in front of it for Meta.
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
- `app/ui/integration_hub.py` is shared by the Integrations page and the builder.
- Addresses in `ONLINE_PLUGINS` (`app/data/integrations.py`) are placeholders; replace them with real
  server URLs. Settings are stored encrypted in the workspace folder (`integrations/`), so a
  backup carries them.
- Tests: `python -m unittest discover tests/integrations`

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

The main navigation groups Overview and Workflows under Workspace, AI Assistant
and AI Agents under AI Studio, and the Action Centre, email and execution history
under Operations.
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
