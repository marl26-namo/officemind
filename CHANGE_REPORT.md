# OfficeMind v19 change report

This report states what is done, what was tested, and what is not done.

## Done in this build

### 1. White default look

- The default look is now white: white side bar and panels, light grey window
  and canvas, dark text, light borders and stronger status colours.
- The company colour still fills the palette. On a white window, a very light
  company colour is made darker so white text on buttons stays easy to read.
- The workflow canvas and the sign-in screen use the same white look.

### 2. Connector update crash

- `app/ops/connectors.py` has one normalisation path for write limits:
  `limit_values()` returns a plain mapping or a list of clear problems.
  `as_limits()` returns a `Limits` value or raises `ConnectorError`.
- Create, update, persistence and the UI form all use this path.
- `Limits` values, full mappings and partial mappings are accepted. A partial
  mapping keeps the other limits from the saved record.
- Updates that omit limits keep the saved values. Unknown fields are rejected.
- These values are rejected with a clear message: strings, nulls, booleans,
  floats, unknown keys, negative numbers, zero payload and over-large numbers.
- Limits are saved as a plain mapping, so they survive the JSON store round trip.

### 3. Project start screen (new sign-in path)

- After sign-in or registration the app shows the project list, not the setup
  wizard: open a project, create a new one, restore a backup, or change the
  project folder.
- Opening a project asks for its own password. Creating a project asks for a
  name, a folder and a password, then creates the encrypted folder and opens it.
  Restoring a backup asks for the file and its password.
- The signed-in email (and name) is remembered in the app settings on this
  computer. The next launch goes straight to the project list. Sign out forgets
  it.
- The project list is built from real workspace folders. It has an empty state.
- The old setup wizard is no longer on the start path. Its files stay in the
  project.

### 4. Organisation branding

- **Settings → Branding and Colours** sets the organisation name, the logo and
  all 23 interface colours with a colour picker and a hex box per colour.
  Changes apply at once.
- The logo replaces the mark in the sidebar and on the project screen. It must
  be PNG, JPEG or WebP and at most 2 MB.
- Everything is stored in `<project>/settings/branding.ofms`, one readable JSON
  file. A project backup includes it because the `settings` folder is part of
  the workspace.
- Export and import move the file. Reset returns to the OfficeMind default.
- A damaged or missing file does not stop the app; the default look is used.

### 5. Company colour and clearer colour groups

- **Settings → Branding and Colours** has a **Company colour** box at the top.
  Pick one colour and OfficeMind builds all 23 interface colours from it: the
  accent, buttons, panels with a light tint of the colour, the text and the
  canvas. A very dark colour is lifted so white text on buttons stays clear.
- The company colour is saved in the `.ofms` file. It is shown when the file is
  opened again. You can still change any of the 23 colours after.
- The colours are now in six groups with clearer names: Window and panels,
  Lines, Text, Accent, Status, Workflow canvas.

### 6. Light and dark switch removed

- The app now has one look. The sun/moon button is gone from the top bar and
  from the sign-in screen.
- The Dark and Light cards are gone from Settings → Appearance. The page keeps
  the display options: language, text size, density and node labels.
- The `.ofms` file no longer stores a theme name. Old files that still contain
  one load without error; that field is ignored. All colours come from the
  colour editors.

### 7. Collapse button moved to the sidebar edge

- The collapse button no longer sits inside the side bar. It now sits on the
  side bar's right edge: half of it over the edge, half on the page.
- When the side bar is narrow, the logo is centred in it and stays clear of the
  button.
- The same button is used in Settings, so you can collapse and expand the side
  bar from either place. Ctrl+B still works.

### 10. Google Sheets through its MCP server

- New `app/services/mcp.py`: JSON-RPC over HTTP for a remote MCP server. It builds
  `initialize`, `notifications/initialized`, `tools/list` and `tools/call`, sends
  `Accept: application/json, text/event-stream`, repeats the `Mcp-Session-Id` and
  `MCP-Protocol-Version` headers, and reads either JSON or a server-sent event stream.
- The **MCP server** type can now sign in with Google. With **Authentication: OAuth** it
  shows a Google client ID, a client secret, a **Sign in with Google** button and an access
  token, so Google's servers need no copied token. A field can now show for more than one
  value of another field (`when` takes a tuple of pairs in
  `visible_fields`, `app/services/integrations.py`).
- Test actions for **MCP server**: **Start a session**, **List the tools** (starts the
  session first, as the protocol requires) and **Call a tool** with a tool name and JSON
  arguments. A tool list answer adds a **Read the tool list** step with the tool names
  (`app/services/integration_tests.py`).
- New preset **Google Sheets (MCP)** for `https://sheetsmcp.googleapis.com/mcp/v1` with
  OAuth and the `spreadsheets` scope. The Test connections page shows the Google sign-in
  button for a Google Sheets integration and for a Google MCP server, and passes the saved
  scopes.
- Tests: new `tests/integrations/test_mcp.py` (headers, messages, session id, event
  streams, tool names, arguments), MCP session and tool-call cases in
  `tests/integrations/test_integration_tests.py`, and a preset case.

### 9. Google Sheets: sign-in button and preset

- New integration type **Google Sheets** (`app/services/integrations.py`) with a
  **Sign in with Google** button. New field kind `signin`, so a type can carry a button
  instead of a value (`app/ui/pages/integration_dialog.py`).
- `app/services/google_sign_in.py` runs the OAuth 2.0 loopback flow with PKCE: it opens
  Google's consent page, receives the code on `http://127.0.0.1:<port>/`, exchanges it at
  `https://oauth2.googleapis.com/token`, and gets fresh access tokens later from the saved
  refresh token. The window is `app/ui/google_sign_in_dialog.py`; it runs on a worker thread
  with a Cancel button.
- Three tests in the Test connections tab: **Read a range**, **Add a row**, **List the tabs**
  (`https://sheets.googleapis.com/v4/spreadsheets/...`). A **Google Sheets** preset is in the
  preset menu and `KIND_FOR_TYPE` maps the type to `HTTP API`.
- The Test connections page shows a **Sign in with Google** button for a Google Sheets
  integration; it saves the new tokens on the integration.
- Tests: `tests/integrations/test_google_sign_in.py` (PKCE, consent address, code exchange,
  refresh, fallback to a saved token, the whole local flow with a browser stand-in),
  Google Sheets cases in `tests/integrations/test_integration_tests.py`, and page / dialog
  cases in `tests/ui`.

### 8. Email tab removed, Test connections tab added

- The **Email** tab and `app/ui/pages/email.py` are removed from the sidebar and the page stack.
- **Connect → Test connections** replaces it (`app/ui/pages/integration_tests.py`,
  `app/services/integration_tests.py`). It tests a saved integration with the person's own
  inputs and shows every step and the system's answer.
- Tests cover payment, status, balance, bank sign-in, transactions, MCP tools, AI models and
  prompts, database reachability, messages, webhooks and custom requests. Presets cover
  PayChangu, Airtel Money, TNM Mpamba, a bank, IFMIS, Sage Intacct, Sage Pastel, QuickBooks,
  Xero, MCP, database and AI model. Secrets never appear in a step.
- New integration type **Sage Intacct** (`app/services/integrations.py`) for the XML API. The
  test tab sends `getAPISession`, `<read>`, `<query>` or any XML function you paste, with the
  login block, to the Intacct gateway. An `<errormessage>` in a 200 answer fails the test.
- `TestInput` gained `multiline`, so the function XML is typed in a small text box.

## Not done

- Sign-in is not connected to the company authentication API yet. The form
  checks the email format and the password presence only. The README explains
  the two handler methods to replace when the API is ready.
- No database code is in the desktop app. Auth will stay a separate Python API.
- Password reset, email verification and MFA are not part of this screen.
- Owner administration, licences and installation heartbeat are not part of
  this build.

## Tests run

| Check | Result |
| --- | --- |
| `python -m compileall -q app tests main.py` | pass |
| `python -m unittest discover tests/ops` | pass (63 tests) |
| `python -m unittest discover tests/ai` | pass (6 tests) |
| `python -m unittest discover tests/agents` | pass (41 tests) |
| `python -m unittest discover tests/integrations` | pass (41 tests) |
| `python -m unittest discover tests/services` | pass (30 tests) |
| `python -m unittest discover tests/workspace` | pass (34 tests) |
| `QT_QPA_PLATFORM=offscreen python -m unittest discover tests/workflows` | pass (2 tests) |
| `QT_QPA_PLATFORM=offscreen python -m unittest discover tests/ui` | pass (83 tests) |

The screen tests prove the flow in an offscreen window: sign-in moves to the
project list, a saved session skips sign-in, sign out clears it, a project is
created and listed. They do not prove a real server sign-in.

## Not tested

- No live authentication API, PostgreSQL or IFMIS/bank/Sage connection.
- The Test connections tab was checked offscreen with a fake transport only. No
  live PayChangu, Airtel Money, TNM Mpamba, bank, IFMIS, Sage, QuickBooks or MCP
  request was sent.
- The Windows build and installer were not made.
- Colour changes were not checked on a real Windows screen. The screen was
  rendered offscreen only.
- Connectors run in simulation unless a gateway URL is configured.
