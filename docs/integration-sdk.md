# Integration development kit

The kit is in `app/automation/sdk/`. It lets a developer add an integration
without changing the workflow engine.

## One folder per integration

```
integrations/plugins/acme_crm/
├── manifest.json     what the app is and what it can do
├── plugin.py         the code
└── README.md         how to use it (optional)
```

Create the folder from the command line:

```bash
python -m app.automation.sdk new integrations/plugins/acme_crm acme_crm "Acme CRM"
```

## manifest.json

```json
{
  "id": "acme_crm",
  "name": "Acme CRM",
  "version": "1.0.0",
  "description": "Find and update customers in Acme CRM.",
  "author": "Acme",
  "auth": "api_key",
  "actions": [
    {
      "key": "find_customer",
      "name": "Find customer",
      "description": "Find a customer by email.",
      "fields": [
        {"name": "email", "label": "Email", "kind": "text", "help": "The customer email."}
      ]
    }
  ]
}
```

Rules:

* `id` is lowercase letters, numbers and `_`.
* `version` is a short text such as `1.0.0`.
* `auth` is `none`, `api_key`, `oauth2` or `basic`.
* Each action needs a unique `key` and a `name`.
* A field `kind` is `text`, `textarea`, `number`, `boolean`, `select` or `secret`.

## plugin.py

```python
def run(action, config, context):
    """Do one action and return its output."""
    if action == "find_customer":
        email = config.get("email", "")
        token = (context.get("secret") or {}).get("api_key", "")
        if not token:
            return {"status": "error",
                    "error": "No API key. Connect the Acme CRM account first."}
        return {"output": {"customer": {"email": email}}}
    return {"status": "error", "error": f"Unknown action {action}."}
```

* `config` holds the field values the person filled in.
* `context["data"]` holds the run data; `context["secret"]` holds the connection.
* Return `{"output": ...}` on success. Return `{"status": "error", "error": "..."}`
  to stop the workflow with a clear message. The message is shown on the step, in
  the Executions screen.

A manifest may also have `"nodes"`: a list of `{"type", "title", "category"}`.
`Plugin.node_specs()` returns them with the plugin id in front, ready to register.

## Check and use it

```bash
python -m app.automation.sdk check integrations/plugins/acme_crm
python -m app.automation.sdk actions integrations/plugins
```

```python
from app.automation.sdk import PluginCatalog

catalog = PluginCatalog().discover("integrations/plugins")
print(catalog.problems)                  # one bad folder never stops the others
print([a["key"] for a in catalog.actions()])
result = catalog.run("acme_crm.find_customer", {"email": "a@example.com"})
```

A plugin folder with a bad manifest is skipped and its problem is saved in
`catalog.problems`.

## For an app inside the canvas

A provider module in `app/automation/integrations/providers/` adds an app to the
node picker with its actions and connection form. See `docs/integrations.md` for
that interface. Use the SDK when the integration is a small action that returns
data: it needs no engine change and no canvas change.
