# OfficeMind AI (PySide6)

Professional desktop automation and AI assistant built with PySide6. Light and dark themes, built-in vector icons.
The AI Agents page lets you create role-based agents (such as Designer, HR, and
Secretary), describe their responsibilities, and configure the work owner's
email/WhatsApp approval route. Agent and contact settings are stored locally;
live message delivery requires a connected integration and backend. The AI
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
├── ui/                       # sign-in, setup wizard, sidebar, logs
└── workflows/
plugin_sdk/                   # plugin protocol, examples and author guide
```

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

Run the focused plugin tests with:

```
python -m unittest discover -s tests
```

## Build a Windows installer

Install PyInstaller and Inno Setup. From the project root in Git Bash, first
build the application as a folder (not a one-file executable):

```
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --onedir --name OfficeMindAI --icon=assets/officemind.ico --add-data "assets;assets" main.py
```

Then compile the installer script from Git Bash:

```
"/c/Program Files (x86)/Inno Setup 6/ISCC.exe" OfficeMindAI.iss
```

The setup program is created at `dist\OfficeMindAI_Setup.exe`.
The `.iss` script installs the complete `dist\OfficeMindAI` folder, adds a
Start Menu shortcut, and offers an optional desktop shortcut.
In PowerShell, use `--icon=assets\officemind.ico` for the PyInstaller command and
`& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" OfficeMindAI.iss` to compile.

## Tips

- Sun/moon button (top right) or Settings → Appearance switches theme; the choice is remembered
- Ctrl+K focuses search, Ctrl+B collapses the sidebar
- Workflows page: "+" opens the node picker, drag from a node's right dot to connect, Delete removes, wheel zooms, middle-drag pans, "Run workflow" simulates a run
- Startup shows a brief YouTube-style red progress line and shimmering content placeholders
- The OfficeMind SVG logo is used for the app and its Windows taskbar/window icon
