# Pieces (the Activepieces design, in Python)

OfficeMind builds every app from the same four parts, the same way Activepieces
does. The code is in `app/pieces/` and is plain Python: no Qt, no TypeScript
and no Activepieces code or file is used at run time.

```
app/pieces/
├── core.py        Piece, Auth, Prop, Action, Trigger, ActionContext
├── registry.py    finds the pieces in app/pieces/library/
├── bridge.py      turns a piece into an engine integration
└── library/
    ├── mcp.py         MCP Client: start a session, list tools, call a tool
    ├── mcp_server.py  MCP Server: trigger on a tool call, reply to the client
    ├── slack.py       Slack: send a message, list channels
    ├── github.py      GitHub: create, comment on and list issues
    └── notion.py      Notion: create a page, query a database, search
```

## The four parts

**Piece** is the app. It declares a key, a name, a description, a category,
a colour, the saved-connection form it uses (`connection_type`) and its sign-in.

**Auth** says how a person signs in. The shapes are the Activepieces shapes:

| Auth | Fields | Ready when |
| --- | --- | --- |
| `NoneAuth` | none | always |
| `SecretTextAuth("api_key")` | API key | the key is filled in |
| `BasicAuth` | username, password | both are filled in |
| `ApiKeyAuth` | API key, header name | the key is filled in |
| `CustomAuth((...))` | your own props | every required prop is filled in |
| `OAuth2Auth(...)` | client id, secret, token, refresh token | a token or a refresh token exists |

`Auth.prepare(values)` returns the values an action needs, with request headers
ready to use. `Auth.refresh(values, http)` returns new values after an expired
token, or `None`.

**Prop** is one typed input: `Property.ShortText`, `LongText`, `Number`,
`Checkbox`, `Json`, `StaticDropdown` and `SecretText`. The key comes from the
display name: `Property.ShortText("Server URL")` is the field `server_url`.

**Action** is one thing the app can do: `name`, `display_name`, `description`,
`props` and a `run(context)` function. `context` holds `auth`, `props`, `http`
and `run`.

**Trigger** is one event that starts a flow: `name`, `display_name`, `type`
(`webhook`, `poll` or `manual`), `props` and `event`.

## Add a piece

One file in `app/pieces/library/` is enough:

```python
from ..core import Action, ActionContext, Piece, Property, SecretTextAuth

def _send(ctx: ActionContext):
    answer = ctx.http.request(
        "POST", "https://api.example.com/messages",
        headers={"Authorization": f"Bearer {ctx.value('api_key')}"},
        json_body={"to": ctx.props["to"], "text": ctx.props["text"]})
    return answer.data

class ExamplePiece(Piece):
    key = "example"
    name = "Example"
    description = "Send a message."
    category = "Messaging"
    connection_type = "Messaging channel"
    auth = SecretTextAuth("api_key", "API key")

    def actions(self):
        return (Action("send", "Send message", "Send one message.",
                       (Property.ShortText("To", required=True),
                        Property.LongText("Text", required=True)),
                       _send, "message", changes_data=True),)

PIECES = (ExamplePiece(),)
```

The registry finds the module on the next start. `bridge.register_pieces()`
publishes it to the workflow engine, so its actions become workflow steps and
its sign-in uses the saved connection of that type.

A piece that a workflow cannot run on its own (the MCP Server piece needs an
HTTP endpoint first) sets `engine_visible = False`. Its actions and triggers
stay in the piece registry.

## MCP

`mcp_client` speaks JSON-RPC 2.0 over HTTP through `app/services/mcp.py`:

1. `initialize`, and keep the `Mcp-Session-Id` header;
2. `notifications/initialized`;
3. `tools/list` or `tools/call`, repeating the session id.

Answers are read as JSON or as a server-sent event stream. The sign-in form is
the saved **MCP server** connection: server URL, and none, a bearer token or an
API key in any header.

Actions: **Start a session**, **List the tools**, **Call a tool** (tool name and
JSON arguments).

`mcp_server` is the other direction: a trigger named **MCP tool call** and an
action named **Reply to MCP client**. The endpoint that serves the protocol for
this piece is not built yet; until then the piece is not published to the
engine.

## Slack, GitHub and Notion

Each app has its own saved-connection type (`Slack`, `GitHub`, `Notion`) that
keeps one token:

| Piece | Connection | Actions |
| --- | --- | --- |
| Slack | bot token (`xoxb-…`) | Send message, List channels |
| GitHub | personal access token (`ghp_…`) | Create issue, List issues, Comment on an issue |
| Notion | integration token (`secret_…`) | Create page, Query database, Search |

Slack answers HTTP 200 with `"ok": false` when it refuses, so the piece reads
that field and reports the Slack error name. GitHub and Notion report errors
through their HTTP status, which the shared client already turns into one clear
message.

In Notion, a page under a page gets its title automatically. A page in a
database needs that database's own property names, so **Properties** takes a
JSON object and is checked before it is sent.

## Tests

```
python -m unittest discover tests/pieces
```
