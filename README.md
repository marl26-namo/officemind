# OfficeMind (PySide6)

Professional desktop automation and AI assistant built with PySide6. Light and dark themes, built-in vector icons.
The AI Agents page is an admin console for staff agents: add your employees (position, email,
phone, who they report to), create an agent for a position such as Secretary, and the agent
answers that employee by email or WhatsApp and runs its own workflows (leave, forwarding
messages, document and transaction approvals, or custom ones) through the organisation
structure. See "Staff agents" below. The AI
assistant supports Groq, Google Gemini, and local Ollama chat models. Plugins
are managed independently from the application and communicate over JSON lines.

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
│   └── brands/               # optional official SVG logos, see README inside
└── app/
    ├── data/                 # static integration catalogs and sample content
    ├── services/             # AI, credentials, plugin runtime, package/backup services
    └── ui/
        ├── theme.py          # colour tokens (dark + light) and the global stylesheet
        ├── icons.py          # built-in vector icon set
        ├── widgets.py        # general themed widgets (cards, badges, charts ...)
        ├── components/       # shared pieces of the sign-in / setup screens
        │   ├── auth_frame.py #   split card with the logo as form background
        │   ├── art.py        #   automation illustration panel
        │   ├── fields.py     #   icon fields, password reveal, select boxes
        │   ├── choice.py     #   selectable cards and app tiles
        │   └── controls.py   #   theme toggle, buttons, password strength meter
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
├── packages/
├── plugins/
├── integrations/             # integration types, validation, storage, node catalog
├── ui/                       # sign-in, setup wizard, sidebar, logs
└── workflows/
plugin_sdk/                   # plugin protocol, examples and author guide
```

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
plug icon in the sidebar). The separate Plugins page is gone.

- **Online apps**: Gmail, Google Drive, Google Sheets, Google Calendar, Outlook Email, GitHub and
  Booking.com are cards you **Add** or **Remove**. MCP servers live in the same "Online apps" group.
- **Add menu**: *Add MCP server*, *Add custom integration*, and *Local plugin packages...* (the
  `.zip` / `.ofmplugin` manager that used to be the Plugins page, now a dialog).
- **Custom integrations** (`integration_dialog.py`): *Name* is a plain text box and the only
  drop-down is the **type**. Each type shows only its own settings, defined in `INTEGRATION_TYPES`
  (`app/services/integrations.py`): MCP server, REST API, Webhook, OAuth app, Database, Mobile money
  and Online banking. MCP servers use the plug icon.
- **Workflow nodes**: everything added is published to the node catalog (`sync_catalog`) and appears
  in the workflow picker, one row per action. An incoming Webhook is a trigger. Removing an
  integration removes its nodes from the canvas.
- `app/ui/integration_hub.py` is shared by the Integrations page and the builder.
- Addresses in `ONLINE_PLUGINS` (`app/data/integrations.py`) are placeholders; replace them with real
  server URLs. Settings are stored in the app data folder (`custom_integrations.json`,
  `installed_plugins.json`); files from older versions are migrated.
- Tests: `python -m unittest discover tests/integrations`

## Sign-in and setup

The app opens on a split **Sign in** screen: the form sits over a large, faint
OfficeMind logo and the automation illustration fills the other side. After
signing in (or creating an account) a five-step **setup wizard** guides the
user: workspace type, details (General / Team / Region tabs), apps to connect,
default AI model, and a final review. It is a local preview: nothing is
authenticated, stored or sent. To add or reorder a step, edit
`app/ui/onboarding/steps/`; to restyle, change tokens in `app/ui/theme.py`.

The `plugin_sdk/` directory contains the developer protocol helpers, example
package, and plugin authoring guide. Tests are grouped by application area.

## Run

```
pip install -r requirements.txt
python main.py
```

## AI providers

Choose **Groq**, **Google Gemini**, or **Ollama (local)** in the assistant.
Configure hosted provider keys from **Settings → AI Models**; on Windows,
OfficeMind stores them in Windows Credential Manager. Environment variables
`GROQ_API_KEY` and `GEMINI_API_KEY` override saved keys. Optional model defaults
can be changed with `GROQ_MODEL`, `GEMINI_MODEL`, and `OLLAMA_MODEL`. Ollama
defaults to `http://127.0.0.1:11434`; set `OLLAMA_URL` to use another local
endpoint.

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

## Plugins

Open **Settings → Plugin Manager** to install a `.ofmplugin` or legacy `.zip` package, enable or
disable it, update it by installing a newer package with the same id, run a
JSON action, or uninstall it. Settings also groups Connections, Approvals, and
Documents under its workspace navigation. Updates intentionally disable the
plugin and clear its previous permission grants so changed code must be
reviewed again.

### OfficeMind file packages and backups

**Settings → File Packages** browses, imports, exports, validates, and creates
the `.ofmplugin`, `.ofmproject`, `.ofmbackup`, `.ofmtheme`, `.ofmsettings`,
`.ofmworkflow`, `.ofmtemplate`, `.ofmdata`, `.ofmprofile`, and `.ofmagent`
formats. These are ZIP archives with a versioned `manifest.json`; SHA-256
checksums are verified before files are previewed or extracted. Package
extraction rejects unsafe paths, symlinks, duplicate entries, and oversized
archives.

Packages may include Ed25519 signatures. Add a publisher's 32-byte public key
under **Trusted publishers** only after independently verifying its SHA-256
fingerprint. OfficeMind reports unsigned or unknown publishers and rejects an
invalid signature from a pinned publisher; a self-declared key is not treated
as trusted. Plugin installation reviews package permissions and leaves
installed plugins disabled until separately enabled.

Create a portable backup from the same page, select components and individual
plugins, and optionally protect it with a password (AES-256-GCM with a
scrypt-derived key). Restores
show the available components and replace only selected app-owned data; a
failed restore rolls back files already replaced. Scheduled backups run while
OfficeMind AI is open. API keys held in Windows Credential Manager and
password-like preference keys are excluded, never serialized in plaintext;
the keys must be re-entered on a new computer. Provider model/endpoint
preferences and selected local settings are included. Importing an
`.ofmsettings` package applies those settings after confirmation; environment
variables still override imported provider model/endpoint values.

The current app persists plugin installations, preferences, agent settings,
and package-owned project/workflow/theme folders. Other data is included when
it exists under the application data directory. Project, theme, workflow, and
other package types can be created from a folder and moved between installs.

The main navigation groups Overview and Workflows under Workspace, AI Assistant
and AI Agents under AI Studio, and email and execution history under Operations.
An AI agent can be assigned to a workflow; assignments are one-to-one, so
reassigning a workflow moves it from its previous agent.

Plugin packages use a root `plugin.json` manifest and support Python,
JavaScript (Node.js), or hybrid Python→JavaScript runtimes. See
[plugin_sdk/README.md](plugin_sdk/README.md) for the manifest, action protocol,
permissions, package limits, and developer examples. The plugin manager
supports app targets including Word, Excel, PowerPoint, Photoshop, CorelDRAW,
and Illustrator; integrations are implemented by plugin authors for the
specific installed desktop application and version.
Python plugins require a Python interpreter in development; the packaged app
looks for Python on `PATH` or at `OFFICEMIND_PYTHON`. JavaScript plugins require
Node.js on `PATH`.

**Security:** plugin processes are isolated from the main app process, but
plugins are not sandboxed from the operating system. Enabled code runs with
the current user's Windows permissions; manifest permissions are cooperative
capability declarations, not OS-enforced restrictions. Only install plugins
from sources you trust.

## Integrations and document automation

OfficeMind uses local Python tooling for Word documents, Excel workbooks, PowerPoint presentations and PDFs. These document-generation capabilities run locally without controlling desktop Office applications. Install the Python libraries listed in `requirements.txt` and use the built-in document workflows.

The Connect area contains **Integrations** for mobile money providers (including TNM Mpamba and Airtel Money), online banking, databases and HTTP APIs. Add a custom integration to save a database connection URL or an HTTP endpoint with method, authentication, headers and JSON body. Use the HTTP Request workflow node to make API calls. Third-party and Google ecosystem capabilities are installed and managed from **Plugins** in the Connect section.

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
Start Menu shortcut, and offers an optional desktop shortcut.
In PowerShell, run `pyinstaller --noconfirm --clean OfficeMindAI.spec` and
`& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" OfficeMindAI.iss` to compile.

## Tips

- Sun/moon button (top right) or Settings → Appearance switches theme; the choice is remembered
- Ctrl+K focuses search, Ctrl+B collapses the sidebar
- Workflows page: "+" opens the node picker, drag from a node's right dot to connect, Delete removes, wheel zooms, middle-drag pans, "Run workflow" simulates a run
- Startup shows a brief YouTube-style red progress line and shimmering content placeholders
- The OfficeMind SVG logo is used for the app and its Windows taskbar/window icon
