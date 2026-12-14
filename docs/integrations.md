# Integrations (Phase 3)

OfficeMind runs apps through one small framework. Every app uses the same steps, so
a new app does not change the workflow engine, the canvas or the settings panel.

## How a step runs

```
workflow canvas
  -> the person picks an integration and an action
  -> integration registry: finds the app, its actions and their inputs
  -> connection manager: loads the saved sign-in details for the run
  -> integration executor: checks the inputs, signs in, runs the action
  -> the output goes into the run data
  -> the next node reads it with {{output_name}}
```

The code lives in `app/automation/integrations/`:

| File | Job |
| --- | --- |
| `base.py` | the standard interface: `Integration`, `ActionSpec`, `InputField`, errors |
| `registry.py` | finds integrations and their actions; discovers the provider modules |
| `connections.py` | loads one saved connection for one run |
| `executor.py` | input checks, sign-in, refresh, timeout, retries, errors, result |
| `http.py` | one HTTP client with timeout and retries |
| `providers/` | one small module per app |

## The standard interface

```python
class Integration:
    key = "gmail"
    name = "Gmail"
    connection_type = "Gmail"

    def actions(self) -> tuple:            # ActionSpec objects
        ...
    def validate_credentials(self, credentials) -> list[str]:
        ...
    def authenticate(self, credentials) -> dict:
        ...
    def refresh_credentials(self, credentials) -> dict | None:
        ...
    def execute(self, action, inputs, context, http) -> Any:
        ...
```

`context` holds the run data plus the authenticated connection values. `http` is the
shared client, so every app gets the same timeout, retry and error rules.

### Validation

* The executor checks required inputs and input types before any request.
* `validate_credentials` names a missing connection setting in plain words.
* The workflow validator shows the same problems at the bottom of the node panel.

### Sign-in refresh

A short-lived token is refreshed in two places:

1. `authenticate` asks for a fresh token when it can (the Google apps use the saved
   refresh token).
2. If the service still answers HTTP 401 or 403, the executor calls
   `refresh_credentials` once and tries the action one more time.

### Timeouts, retries and errors

* Default timeout: 30 seconds per request (each integration can pass its own).
* Retries: 2 by default, only for timeouts and busy answers (408, 425, 429, 5xx).
* Errors are typed: `CredentialError`, `AuthError`, `ActionError`, `ServiceError`,
  `IntegrationTimeout`. The workflow step shows one clear message, and the run
  record keeps the step's input, output and status.

### Connections

A node keeps a connection id, never a key. The values live once in the workspace's
encrypted `credentials/` folder, so changing a key in one place changes it for every
workflow. See `services/connections.py` and `services/vault.py`.

## Built-in integrations

| App | Actions |
| --- | --- |
| Gmail | Send email, Read emails, Search emails |
| Google Sheets | Read rows, Append rows, Update rows |
| Google Calendar | Create event, Update event, Delete event, List events |
| Google Drive | Upload file, Download file, Search files |
| WhatsApp | Send message, Send template |
| Telegram | Send message, Get updates |
| PostgreSQL | Run query, Insert row, Update rows |
| MySQL | Run query, Insert row, Update rows |
| REST API | GET, POST, PUT, DELETE |
| Airtel Money | Collect payment, Send money, Check status |
| TNM Mpamba | Collect payment, Send money, Check status |

The Google apps sign in with the saved Google connection (client ID, client secret
and refresh token). The database apps use the `Database` connection type
(`postgresql://…` or `mysql://…`). WhatsApp uses the `Messaging channel` connection
type; Telegram uses its own `Telegram` type. Airtel Money and TNM Mpamba use the
`Mobile money` type.

## Add an integration

1. Create one module in `app/automation/integrations/providers/`.
2. Subclass `Integration`, set `key`, `name`, `description`, `connection_type`, and
   write `actions()` and `execute()`.
3. End the module with `INTEGRATIONS = (YourIntegration(),)`.
4. Add one entry to `app/data/integrations.py` so the app appears in the picker.

The registry imports every module in the folder by itself. No engine, canvas or
executor change is needed. An app can also be added at run time:

```python
from app.automation.integrations import default_registry
default_registry().register(MyIntegration())
```

## Test an integration

* **In the canvas:** open the integration node, fill the action inputs and click
  **Test this step**. A test run uses the connection but sends nothing to the app.
* **In code:** `IntegrationExecutor().test("gmail", "send", inputs, credentials)`.
* **Headless tests** give `HttpClient` a fake transport, so no test contacts the
  internet. See `tests/automation/test_integrations.py`.

## Security notes

* Secrets are kept in the encrypted workspace folder, not in `.flow` files.
* Test runs (the default) do not call the service.
* A live run only sends what the action says. Actions that change remote data are
  marked `changes_data=True` in their definition.
* Database names and column names are checked before they go into SQL. Values are
  always sent as query parameters.
