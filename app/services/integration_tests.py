"""Connection tests for saved integrations.

Every integration type has a small set of test actions. An action names the inputs
a person types (an amount, a phone number, a query) and the ordered calls that run.
A test contacts the real system only through the transport given to it, and reports
every step, so a connection is checked before a workflow uses it.

Typical uses:

* collect a payment with PayChangu, Airtel Money or TNM Mpamba;
* sign in to a bank, IFMIS, Sage Pastel or QuickBooks;
* list the tools of an MCP server;
* read the models of an AI provider;
* reach a database server.

Plain Python, no Qt, so the whole thing can be tested headless.
"""
from __future__ import annotations

import json
import os
import re
import socket
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape as _xml_escape

from . import ai, google_sign_in, mcp

TIMEOUT = 15
MAX_ANSWER = 2000

# Sage Intacct accepts every XML function at one gateway address.
INTACCT_ENDPOINT = "https://api.intacct.com/ia/xml/xmlgw.phtml"
# Google Sheets uses one API address and the spreadsheet ID from the saved link.
SHEETS_ENDPOINT = "https://sheets.googleapis.com/v4/spreadsheets"
# Google's own Sheets MCP server (Streamable HTTP). It needs your OAuth client.
MCP_SHEETS_ENDPOINT = "https://sheetsmcp.googleapis.com/mcp/v1"
GOOGLE_SHEETS_SCOPES = "https://www.googleapis.com/auth/spreadsheets"


# --------------------------------------------------------------------- actions
@dataclass(frozen=True)
class TestInput:
    key: str
    label: str
    placeholder: str = ""
    default: str = ""
    required: bool = True
    multiline: bool = False


@dataclass(frozen=True)
class TestAction:
    key: str
    label: str
    hint: str = ""
    inputs: tuple = ()
    changes_data: bool = False      # the test sends a real request that may change data


_AMOUNT = TestInput("amount", "Amount", "1000", "1000")
_PHONE = TestInput("phone", "Phone number", "0991234567")
_REFERENCE = TestInput("reference", "Your reference", "TEST-0001", "TEST-0001")
_MESSAGE = TestInput("message", "Message", "Test from OfficeMind", "Test from OfficeMind")
_ADDRESS = TestInput("to", "Send to", "Phone number or address")

_INTACCT_OBJECT = TestInput("object", "Object name", "GLACCOUNT", "GLACCOUNT")
_INTACCT_READ_INPUTS = (_INTACCT_OBJECT,
                        TestInput("key", "Record key", "1000"))
_INTACCT_QUERY_INPUTS = (_INTACCT_OBJECT,
                         TestInput("fields", "Fields (comma separated)", "*, or ACCOUNTNO, TITLE",
                                   "*"))
_INTACCT_FUNCTION = TestInput(
    "function", "Function XML", "<create><GLACCOUNT>...</GLACCOUNT></create>",
    "<getAPISession/>", multiline=True)

_SHEET_RANGE = TestInput("range", "Sheet and range", "Sheet1!A1:D20", "Sheet1!A1:D20")
_SHEET_VALUES = TestInput("values", "Row values (JSON)", '["Ada", 10, "2026-12-10"]',
                          '["Test row"]')

_REQUEST_INPUTS = (
    TestInput("path", "Path", "/items", "/"),
    TestInput("method", "Method", "GET", "GET"),
    TestInput("body", "Body (JSON)", '{"test": true}', "{}", required=False),
)

_MCP_TOOL = TestInput("tool", "Tool name", "get_values", "get_values")
_MCP_ARGUMENTS = TestInput(
    "arguments", "Arguments (JSON)",
    '{"spreadsheet_id": "…", "range": "Sheet1!A1:D20"}',
    '{\n  "spreadsheet_id": "PASTE_THE_SPREADSHEET_ID",\n  "range": "Sheet1!A1:D20"\n}',
    multiline=True)

ACTIONS: dict[str, tuple[TestAction, ...]] = {
    "Mobile money": (
        TestAction("collect", "Collect a payment",
                   "Sends a payment request to the provider.", (_AMOUNT, _PHONE, _REFERENCE), True),
        TestAction("status", "Check a payment status",
                   "Asks the provider about one reference.", (_REFERENCE,)),
        TestAction("balance", "Read the wallet balance", "", ()),
    ),
    "Online banking": (
        TestAction("login", "Sign in (get a token)",
                   "Asks the bank for an access token.", ()),
        TestAction("balance", "Read the accounts", "", ()),
        TestAction("transactions", "List transactions", "", ()),
    ),
    "REST API": (
        TestAction("ping", "Call the base address", "", ()),
        TestAction("request", "Send your own request",
                   "Choose a path, a method and a body.", _REQUEST_INPUTS, True),
    ),
    "MCP server": (
        TestAction("initialize", "Start a session",
                   "Sends the MCP initialize request.", ()),
        TestAction("tools", "List the tools",
                   "Starts a session, then shows the tools the AI can use.", ()),
        TestAction("call", "Call a tool",
                   "Starts a session, then runs one tool with your arguments.",
                   (_MCP_TOOL, _MCP_ARGUMENTS), True),
    ),
    "AI provider": (
        TestAction("models", "List the models", "", ()),
        TestAction("generate", "Ask for a short reply",
                   "Sends one short prompt.", (
                       TestInput("prompt", "Prompt", "Say hello", "Say hello in one line."),), True),
    ),
    "Database": (
        TestAction("connect", "Check the connection",
                   "Opens a network connection to the server. A query runs in a workflow step.", ()),
    ),
    "OAuth app": (
        TestAction("sign_in", "Open the sign-in page",
                   "Checks that the authorization address answers.", ()),
        TestAction("token", "Check the token endpoint",
                   "Checks that the token address answers.", ()),
    ),
    "Messaging channel": (
        TestAction("send", "Send a test message",
                   "Sends one real message.", (_ADDRESS, _MESSAGE), True),
        TestAction("receive", "Check the receiving path",
                   "Checks that a receiving path is set.", ()),
    ),
    "Webhook": (
        TestAction("send", "Send a test event",
                   "Posts one test event to the destination.", (
                       TestInput("event", "Event name", "order.created", "test.event"),), True),
        TestAction("receive", "Check the receiving path", "", ()),
    ),
    "Sage Intacct": (
        TestAction("session", "Test sign-in (get an API session)",
                   "Sends getAPISession and shows the session id.", ()),
        TestAction("read", "Read one record",
                   "Reads one record by its key.", _INTACCT_READ_INPUTS),
        TestAction("query", "Run a query",
                   "Reads records of one object.", _INTACCT_QUERY_INPUTS),
        TestAction("function", "Send any XML function",
                   "Paste the XML inside <function>. Create, update, delete, lookup "
                   "and object-specific functions all work here.",
                   (_INTACCT_FUNCTION,), True),
    ),
    "Google Sheets": (
        TestAction("read", "Read a range",
                   "Reads the cells of one range.", (_SHEET_RANGE,)),
        TestAction("append", "Add a row",
                   "Adds one row at the end of the sheet.", (_SHEET_RANGE, _SHEET_VALUES), True),
        TestAction("tabs", "List the tabs",
                   "Shows the tab names of the spreadsheet.", ()),
    ),
    "Custom": (
        TestAction("ping", "Call the base address", "", ()),
        TestAction("request", "Send your own request", "", _REQUEST_INPUTS, True),
    ),
}

REQUIRED_CONFIG = {
    "Mobile money": ("url",),
    "Online banking": ("url",),
    "REST API": ("url",),
    "MCP server": ("url",),
    "AI provider": ("url", "model"),
    "Database": ("connection",),
    "OAuth app": ("auth_url", "token_url"),
    "Messaging channel": (),
    "Webhook": (),
    "Sage Intacct": ("url", "company_id", "user_id", "password", "sender_id", "sender_password"),
    "Google Sheets": ("url",),
    "Custom": ("url",),
}


def actions_for_test(type_name: str) -> tuple[TestAction, ...]:
    return ACTIONS.get(type_name, ACTIONS["Custom"])


def action_for(type_name: str, action_key: str) -> TestAction:
    options = actions_for_test(type_name)
    return next((a for a in options if a.key == action_key), options[0])


def default_action(type_name: str) -> str:
    return actions_for_test(type_name)[0].key


# -------------------------------------------------------------------- presets
# Ready-made settings for the systems people connect most often. The values only
# fill in addresses and public details; keys and account numbers stay empty.
PRESETS = (
    {"name": "PayChangu", "type": "Mobile money",
     "description": "Card and mobile money payments (Malawi).",
     "values": {"environment": "Sandbox", "url": "https://api.paychangu.com"}},
    {"name": "Airtel Money", "type": "Mobile money",
     "description": "Airtel Money collections and payouts.",
     "values": {"environment": "Sandbox", "url": "https://openapi.airtel.africa"}},
    {"name": "TNM Mpamba", "type": "Mobile money",
     "description": "TNM Mpamba collections and payouts.",
     "values": {"environment": "Sandbox"}},
    {"name": "Bank", "type": "Online banking",
     "description": "A bank's business API: balances, transactions and transfers.",
     "values": {"environment": "Sandbox"}},
    {"name": "IFMIS", "type": "REST API",
     "description": "Government integrated financial management system.",
     "values": {}},
    {"name": "Sage Pastel", "type": "REST API",
     "description": "Sage Pastel / Evolution accounting.",
     "values": {}},
    {"name": "Sage Intacct", "type": "Sage Intacct",
     "description": "Sage Intacct XML web services: read, query and any function.",
     "values": {"environment": "Live", "url": INTACCT_ENDPOINT}},
    {"name": "Google Sheets (MCP)", "type": "MCP server",
     "description": "Google's own Sheets MCP server: sign in, then list or call its tools.",
     "values": {"connection": "Server URL", "url": MCP_SHEETS_ENDPOINT,
                "auth": "OAuth", "scopes": GOOGLE_SHEETS_SCOPES}},
    {"name": "Google Sheets", "type": "Google Sheets",
     "description": "Read and write rows of a Google Sheet after one sign-in.",
     "values": {}},
    {"name": "QuickBooks", "type": "OAuth app",
     "description": "QuickBooks Online accounting.",
     "values": {"auth_url": "https://appcenter.intuit.com/connect/oauth2",
                "token_url": "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"}},
    {"name": "Xero", "type": "OAuth app",
     "description": "Xero accounting.",
     "values": {"auth_url": "https://login.xero.com/identity/connect/authorize",
                "token_url": "https://identity.xero.com/connect/token"}},
    {"name": "MCP server", "type": "MCP server",
     "description": "Any Model Context Protocol server. Its tools become workflow steps.",
     "values": {}},
    {"name": "Database", "type": "Database",
     "description": "PostgreSQL, MySQL, SQLite, MongoDB or Supabase.",
     "values": {}},
    {"name": "AI model", "type": "AI provider",
     "description": "OpenAI, Claude, Gemini, Groq, Ollama or your own server.",
     "values": {}},
    {"name": "NVIDIA NIM", "type": "AI provider",
     "description": "NVIDIA's hosted models at integrate.api.nvidia.com.",
     "values": {"api_format": "OpenAI-compatible",
                "url": "https://integrate.api.nvidia.com/v1",
                "body": '{\n  "temperature": 1,\n  "top_p": 1,\n  "reasoning_effort": "high"\n}'}},
)


# ------------------------------------------------------------------ transport
def live_transport(call: dict) -> dict:
    """Contact the real system. Answers are returned; network failures are raised."""
    timeout = float(call.get("timeout") or TIMEOUT)
    kind = call.get("kind", "http")
    if kind == "file":
        path = str(call.get("path") or "")
        if not os.path.exists(path):
            raise ConnectionError(f"The file was not found: {path}")
        return {"status": 200, "body": f"File found: {path}"}
    if kind == "socket":
        host, port = str(call.get("host") or ""), int(call.get("port") or 0)
        if not host or not port:
            raise ConnectionError("The connection details have no host or port.")
        with socket.create_connection((host, port), timeout=timeout):
            return {"status": 200, "body": f"Connected to {host}:{port}"}
    url = str(call.get("url") or "")
    if not url:
        raise ConnectionError("There is no address to call.")
    body = call.get("body")
    data = None
    if body not in (None, ""):
        data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
    headers = {"User-Agent": "OfficeMind", **(call.get("headers") or {})}
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    request = Request(url, data=data, method=str(call.get("method") or "GET"), headers=headers)
    try:
        with urlopen(request, timeout=timeout) as answer:          # noqa: S310 - https or localhost
            raw = answer.read(256 * 1024)
            return {"status": answer.status,
                    "body": _parse(raw, answer.headers.get("Content-Type", "")),
                    "headers": {str(k).lower(): str(v) for k, v in answer.headers.items()},
                    "url": answer.geturl()}
    except HTTPError as exc:
        raw = exc.read(64 * 1024) if exc.fp else b""
        return {"status": exc.code, "body": _parse(raw) or str(exc.reason), "url": url}
    except (URLError, OSError) as exc:
        raise ConnectionError(f"The system was not reached: {exc}") from exc


def _parse(raw: bytes, content_type: str = ""):
    text = raw.decode("utf-8", errors="replace") if raw else ""
    if not text:
        return ""
    # An MCP server may answer with a server-sent event stream instead of JSON.
    if "text/event-stream" in (content_type or "").lower() or \
            text.lstrip().startswith(("data:", "event:")):
        events = mcp.sse_payloads(text)
        if events:
            return events[-1]
    try:
        return json.loads(text)
    except ValueError:
        return text[:MAX_ANSWER]


# -------------------------------------------------------------------- helpers
def _base(config: dict) -> str:
    return str(config.get("url") or "").strip().rstrip("/")


def _auth_headers(config: dict) -> dict:
    """Sign-in headers from the saved settings. Secrets are never written to a step."""
    auth = str(config.get("auth") or "None")
    headers: dict[str, str] = {}
    if auth == "Bearer token" and config.get("token"):
        headers["Authorization"] = f"Bearer {config['token']}"
    elif auth == "API key" and config.get("api_key"):
        headers[str(config.get("header_name") or "X-API-Key")] = str(config["api_key"])
    elif auth == "Basic" and config.get("username"):
        import base64
        raw = f"{config.get('username', '')}:{config.get('password', '')}".encode("utf-8")
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
    if config.get("api_key") and not headers:
        style = str(config.get("api_format") or "")
        if style == "Anthropic Messages":
            headers["x-api-key"] = str(config["api_key"])
            headers["anthropic-version"] = str(config.get("api_version") or "2023-06-01")
        elif style == "Google Gemini":
            headers["x-goog-api-key"] = str(config["api_key"])
        else:
            headers["Authorization"] = f"Bearer {config['api_key']}"
    for source in (config.get("headers"), config.get("extra")):
        if isinstance(source, str) and source.strip():
            try:
                extra = json.loads(source)
            except ValueError:
                continue
            if isinstance(extra, dict):
                headers.update({str(k): str(v) for k, v in extra.items()})
    return headers


def _number(value: str):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


def _json_body(text: str):
    stripped = (text or "").strip()
    if not stripped:
        return None
    return json.loads(stripped)


def _template(text: str, values: dict) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def _http(method: str, url: str, headers: dict, body=None) -> dict:
    return {"kind": "http", "method": method, "url": url, "headers": headers, "body": body}


def _detail(call: dict, answer: dict, ms: int) -> str:
    parts = []
    status = answer.get("status")
    if status:
        parts.append(f"HTTP {status}")
    parts.append(f"{ms} ms")
    body = answer.get("body")
    if isinstance(body, dict):
        keys = ", ".join(sorted(str(k) for k in body)[:6])
        parts.append(f"answer: {keys}" if keys else "answer: empty object")
    elif isinstance(body, str) and body:
        parts.append(body[:120])
    return " · ".join(parts)


def _answer_text(answer: dict) -> str:
    body = answer.get("body")
    if isinstance(body, (dict, list)):
        try:
            return json.dumps(body, indent=2, ensure_ascii=False)[:MAX_ANSWER]
        except (TypeError, ValueError):
            return str(body)[:MAX_ANSWER]
    return str(body or "")[:MAX_ANSWER]


def _mask(url: str) -> str:
    return url or ""


# --------------------------------------------------------------- Sage Intacct
def _xml(text) -> str:
    return _xml_escape(str(text), {'"': "&quot;"})


def _intacct_request(config: dict, function: str, controlid: str) -> str:
    """One authenticated XML request. The login block needs no earlier session."""
    return "\n".join((
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<request>",
        "  <control>",
        f"    <senderid>{_xml(config.get('sender_id', ''))}</senderid>",
        f"    <password>{_xml(config.get('sender_password', ''))}</password>",
        f"    <controlid>{_xml(controlid)}</controlid>",
        "    <uniqueid>false</uniqueid>",
        "    <dtdversion>3.0</dtdversion>",
        "  </control>",
        "  <operation>",
        "    <authentication>",
        "      <login>",
        f"        <userid>{_xml(config.get('user_id', ''))}</userid>",
        f"        <companyid>{_xml(config.get('company_id', ''))}</companyid>",
        f"        <password>{_xml(config.get('password', ''))}</password>",
        "      </login>",
        "    </authentication>",
        "    <content>",
        f'      <function controlid="{_xml(controlid)}">',
        "        " + function.strip(),
        "      </function>",
        "    </content>",
        "  </operation>",
        "</request>",
    ))


def _intacct_problem(body) -> str:
    """An error in a 200 answer still means the function did not run."""
    text = body if isinstance(body, str) else ""
    lower = text.lower()
    if "<errormessage" not in lower:
        return ""
    start = lower.find("<description>")
    if start == -1:
        return "Sage Intacct returned an error. Read the raw answer."
    start += len("<description>")
    end = lower.find("</description>", start)
    detail = text[start:end if end != -1 else len(text)].strip()
    return f"Sage Intacct returned an error: {detail}" if detail else \
        "Sage Intacct returned an error. Read the raw answer."


def _intacct_summary(body) -> str:
    text = body if isinstance(body, str) else ""
    if "<status>success</status>" in text.lower():
        return "The gateway answered with status success."
    return "The gateway answered without an error message."


# --------------------------------------------------------------- Google Sheets
def spreadsheet_id(value) -> str:
    """The ID inside a Google Sheets link, or the ID itself."""
    text = str(value or "").strip()
    match = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", text)
    if match:
        return match.group(1)
    return text.split("?")[0].split("#")[0].strip("/ ")


def _sheet_cells(value) -> str:
    """A range such as ``Sheet1!A1:D20``, ready to sit in an address."""
    text = str(value or "").strip() or "Sheet1!A1:D20"
    return quote(text)


def _sheet_rows(text) -> dict:
    """The body of an append call: a JSON list, or a list of lists."""
    raw = (text or "").strip() or '["Test row"]'
    try:
        values = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"The row values are not valid JSON: {exc}") from exc
    if not isinstance(values, list) or not values:
        raise ValueError('Give the row as a JSON list, for example ["Ada", 10].')
    rows = values if all(isinstance(item, list) for item in values) else [values]
    return {"values": rows, "majorDimension": "ROWS"}


def _sheet_token(config: dict) -> str:
    try:
        return google_sign_in.access_token(config)
    except google_sign_in.GoogleSignInError as exc:
        raise ValueError(str(exc)) from exc


def _mcp_session(token: str, entries: list[dict]):
    """Later MCP requests: the session id and protocol version of the first answer."""
    def after(answer: dict):
        headers = mcp.headers(token, mcp.session_from(answer), mcp.version_from(answer))
        return [{**entry, "request": {**entry["request"], "headers": headers}}
                for entry in entries]
    return after


# ------------------------------------------------------------------- requests
def _calls(type_name: str, action: TestAction, config: dict, values: dict) -> list[dict]:
    """The ordered calls for this test. Each call carries its name and request."""
    url, headers = _base(config), _auth_headers(config)

    def call(name, request):
        return {"name": name, "request": {**request, "address": _mask(request.get("url", ""))}}

    if type_name == "Mobile money":
        if action.key == "collect":
            body = {"amount": _number(values["amount"]),
                    "currency": str(config.get("currency") or "MWK"),
                    "phone": values["phone"], "reference": values["reference"]}
            return [call("Send the payment request", _http("POST", url, headers, body))]
        if action.key == "status":
            return [call("Ask for the payment status",
                         _http("GET", f"{url}/{values['reference']}", headers))]
        return [call("Read the balance", _http("GET", f"{url}/balance", headers))]

    if type_name == "Online banking":
        if action.key == "login":
            body = {"client_id": config.get("client_id", ""),
                    "client_secret": config.get("client_secret", ""),
                    "grant_type": "client_credentials"}
            return [call("Ask the bank for a token", _http("POST", f"{url}/oauth/token", headers, body))]
        if action.key == "balance":
            return [call("Read the accounts", _http("GET", f"{url}/accounts", headers))]
        return [call("List the transactions", _http("GET", f"{url}/transactions", headers))]

    if type_name == "MCP server":
        token = ""
        if str(config.get("auth") or "None") == "OAuth":
            try:
                token = "Bearer " + google_sign_in.access_token(config)
            except google_sign_in.GoogleSignInError as exc:
                raise ValueError(str(exc)) from exc
        headers = mcp.headers(token)
        start = call("Start a session", _http("POST", url, headers, mcp.initialize()))
        if action.key == "initialize":
            return [start]
        if action.key == "call":
            name = str(values.get("tool") or "").strip()
            if not name:
                raise ValueError("Type the name of the tool to call.")
            arguments = mcp.tool_arguments(values.get("arguments"))
            later = call(f"Call the tool {name}",
                         _http("POST", url, headers, mcp.call_tool(name, arguments)))
        else:
            later = call("List the tools", _http("POST", url, headers, mcp.list_tools()))
        ready = call("Tell the server the session is ready",
                     _http("POST", url, headers, mcp.initialized()))
        return [{**start, "after": _mcp_session(token, [ready, later])}]

    if type_name == "AI provider":
        style = str(config.get("api_format") or "OpenAI-compatible")
        if action.key == "models":
            return [call("List the models",
                         _http("GET", ai.models_endpoint(url, style), headers))]
        prompt = values.get("prompt", "Say hello in one line.")
        model = str(config.get("model") or "")
        # Fields the person typed as JSON, for a service with its own fields.
        extra = ai.extra_body(config)
        if style == "Anthropic Messages":
            body = {**extra, "model": model, "max_tokens": 32,
                    "messages": [{"role": "user", "content": prompt}]}
        elif style == "Google Gemini":
            body = {**extra, "contents": [{"parts": [{"text": prompt}]}]}
        elif style == "Ollama":
            body = {**extra, "model": model, "prompt": prompt, "stream": False}
        else:
            body = {**extra, "model": model, "max_tokens": 32,
                    "messages": [{"role": "user", "content": prompt}]}
        target = ai.chat_endpoint(url, style, model)
        return [call("Ask the model", _http("POST", target, headers, body))]

    if type_name == "Database":
        connection = str(config.get("connection") or "").strip()
        engine = str(config.get("engine") or "PostgreSQL")
        if engine == "SQLite" or connection.endswith((".db", ".sqlite", ".sqlite3")):
            return [{"name": "Find the database file",
                     "request": {"kind": "file", "path": connection, "address": connection}}]
        if "://" in connection:
            parts = urlparse(connection)
            host = parts.hostname or ""
            port = parts.port or {"MySQL": 3306, "MongoDB": 27017}.get(engine, 5432)
        else:
            host, port = connection, {"MySQL": 3306, "MongoDB": 27017}.get(engine, 5432)
        return [{"name": f"Connect to {host}:{port}",
                 "request": {"kind": "socket", "host": host, "port": port,
                             "address": f"{host}:{port}"}}]

    if type_name == "Sage Intacct":
        target = url or INTACCT_ENDPOINT
        headers = {"Content-Type": "application/xml; charset=utf-8"}
        controlid = "om-" + uuid.uuid4().hex[:10]
        if action.key == "session":
            function, name = "<getAPISession/>", "Ask for an API session"
        elif action.key == "read":
            function = ("<read><object>{o}</object><keys>{k}</keys><fields>*</fields></read>"
                        .format(o=_xml(values["object"]), k=_xml(values["key"])))
            name = f"Read one {values['object']} record"
        elif action.key == "query":
            fields = [f.strip() for f in str(values.get("fields") or "*").split(",") if f.strip()]
            select = "".join(f"<field>{_xml(f)}</field>" for f in fields) or "<field>*</field>"
            function = f"<query><object>{_xml(values['object'])}</object><select>{select}</select></query>"
            name = f"Query {values['object']}"
        else:
            function = str(values.get("function") or "").strip()
            if not function:
                raise ValueError("Paste the XML of the function to send.")
            name = "Send your XML function"
        xml = _intacct_request(config, function, controlid)
        return [call(name, _http("POST", target, headers, xml))]

    if type_name == "Google Sheets":
        sheet = spreadsheet_id(config.get("url"))
        if not sheet:
            raise ValueError("Add the spreadsheet link or ID on the integration first.")
        headers = {"Authorization": f"Bearer {_sheet_token(config)}",
                   "Accept": "application/json"}
        cells = _sheet_cells(values.get("range"))
        base = f"{SHEETS_ENDPOINT}/{sheet}"
        shown = str(values.get("range") or "Sheet1!A1:D20").strip()
        if action.key == "read":
            return [call(f"Read {shown} from the sheet",
                         _http("GET", f"{base}/values/{cells}?valueInputOption=RAW", headers))]
        if action.key == "append":
            body = _sheet_rows(values.get("values"))
            return [call(f"Add one row at {shown}",
                         _http("POST", f"{base}/values/{cells}:append?valueInputOption=USER_ENTERED",
                               headers, body))]
        return [call("List the tabs of the spreadsheet",
                     _http("GET", f"{base}?fields=sheets.properties", headers))]

    if type_name == "OAuth app":
        if action.key == "sign_in":
            target = str(config.get("auth_url") or "")
            return [call("Open the sign-in page", _http("GET", target, {}))]
        target = str(config.get("token_url") or "")
        return [call("Reach the token endpoint", _http("GET", target, headers))]

    if type_name == "Messaging channel":
        if action.key == "send":
            template = config.get("body") or ""
            if template.strip():
                body = _json_body(_template(template, {"to": values["to"],
                                                       "message": values["message"],
                                                       "sender": config.get("sender_id", "")}))
            else:
                body = {"to": values["to"], "message": values["message"]}
            return [call("Send the message", _http("POST", url, headers, body))]
        return []

    if type_name == "Webhook":
        if action.key == "send":
            body = {"event": values.get("event", "test.event"),
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                    "test": True}
            return [call("Send the test event", _http("POST", url, _auth_headers(config), body))]
        return []

    # Custom and anything unknown
    if action.key == "ping":
        return [call("Call the base address", _http("GET", url, headers))]
    path = str(values.get("path") or "/")
    target = path if path.startswith("http") else url + ("" if path.startswith("/") else "/") + path
    method = str(values.get("method") or "GET").upper()
    try:
        body = _json_body(values.get("body", "")) if method != "GET" else None
    except ValueError as exc:
        raise ValueError(f"The body is not valid JSON: {exc}") from exc
    return [call("Send your request", _http(method, target, headers, body))]


# ------------------------------------------------------------------- snippet
_SECRET_FIELDS = ("token", "api_key", "password", "sender_password", "client_secret",
                  "refresh_token", "verify_token", "secret")


def _secret_values(config: dict) -> set[str]:
    return {str(config[key]) for key in _SECRET_FIELDS
            if str(config.get(key) or "").strip()}


def _shown(value, secrets: set[str]) -> str:
    """A header value with any saved secret replaced by a placeholder."""
    text = str(value)
    for secret in secrets:
        if secret and secret in text:
            return text.replace(secret, "PASTE_YOUR_KEY_HERE")
    return text


def request_snippet(type_name: str, config: dict, action_key: str = "",
                    inputs: dict | None = None) -> str:
    """A ready-to-run ``requests`` example of the call this integration makes.

    Any HTTP API, including one with no preset (an NVIDIA model endpoint, for
    example), can be copied from here and used in a Code node or another program.
    The lines come from the same call list as the test, so the address, the headers
    and the body match what OfficeMind sends. Secrets are left out.
    """
    config = config or {}
    action = action_for(type_name, action_key or default_action(type_name))
    values = {item.key: str((inputs or {}).get(item.key) or item.default)
              for item in action.inputs}
    try:
        calls = _calls(type_name, action, config, values)
    except (ValueError, KeyError) as exc:
        return f"# The request could not be built: {exc}"
    requests_ = [entry for entry in calls
                 if entry.get("request", {}).get("kind", "http") == "http"]
    if not requests_:
        return "# This integration sends no HTTP request."
    secrets = _secret_values(config)
    chunks: list[str] = []
    many = len(requests_) > 1
    for index, entry in enumerate(requests_):
        request = entry["request"]
        suffix = f"_{index + 1}" if many else ""
        method = str(request.get("method") or "GET").lower()
        headers = {str(k): _shown(v, secrets)
                   for k, v in (request.get("headers") or {}).items()}
        body = request.get("body")
        lines = [f"# {entry.get('name', 'Request')}",
                 f"url{suffix} = {json.dumps(str(request.get('url') or ''))}"]
        if headers:
            lines.append(f"headers{suffix} = {json.dumps(headers, indent=4)}")
        if body not in (None, ""):
            if isinstance(body, str):
                lines.append(f"payload{suffix} = {json.dumps(body)}")
                send = f"data=payload{suffix}"
            else:
                lines.append(f"payload{suffix} = {json.dumps(body, indent=4)}")
                send = f"json=payload{suffix}"
            pieces = [f"url{suffix}"]
            if headers:
                pieces.append(f"headers=headers{suffix}")
            pieces += [send, "timeout=30"]
            lines.append(f"response{suffix} = requests.{method}({', '.join(pieces)})")
        else:
            pieces = [f"url{suffix}"]
            if headers:
                pieces.append(f"headers=headers{suffix}")
            pieces.append("timeout=30")
            lines.append(f"response{suffix} = requests.{method}({', '.join(pieces)})")
        lines.append(f"print(response{suffix}.status_code, response{suffix}.text[:1000])")
        chunks.append("\n".join(lines))
    return "import requests\n\n" + "\n\n".join(chunks) + "\n"


# --------------------------------------------------------------------- runner
def run_test(type_name: str, config: dict, action_key: str, inputs: dict | None = None,
             transport=None, timeout: float = TIMEOUT) -> dict:
    """Run one test and return every step with the system's answer.

    ``transport`` is a callable that takes one call dict and returns
    ``{"status": int, "body": ...}``. Tests inject a fake one; the page uses
    :func:`live_transport`.
    """
    config = config or {}
    inputs = inputs or {}
    action = action_for(type_name, action_key)
    values = {item.key: str(inputs.get(item.key) or item.default) for item in action.inputs}
    result = {"type": type_name, "action": action.key, "label": action.label,
              "ok": False, "steps": [], "changes_data": action.changes_data,
              "answer": "", "finished": datetime.now(timezone.utc).isoformat()}

    def step(name, ok, detail="", **extra):
        result["steps"].append({"name": name, "ok": bool(ok), "detail": detail, **extra})

    # 1. saved settings
    missing = [key for key in REQUIRED_CONFIG.get(type_name, ("url",))
               if not str(config.get(key) or "").strip()]
    if type_name in ("Messaging channel", "Webhook"):
        if not str(config.get("url") or config.get("path") or "").strip():
            missing = ["url"]
    if missing:
        step("Check the saved settings", False,
             "Add these settings on the integration first: " + ", ".join(missing) + ".")
        return result
    address = ""
    if config.get("url"):
        address = _base(config)
    elif config.get("auth_url"):
        address = str(config["auth_url"])
    elif config.get("connection"):
        address = str(config["connection"])
    elif config.get("path"):
        address = str(config["path"])
    step("Settings are complete", True, f"{type_name} · {address}"
         if address else f"{type_name} · settings are complete")

    # 2. inputs
    lacking = [item.label for item in action.inputs
               if item.required and not str(values.get(item.key) or "").strip()]
    if lacking:
        step("Your inputs are ready", False, "Fill in: " + ", ".join(lacking) + ".")
        return result
    if action.inputs:
        shown = " · ".join(f"{item.label}: {values[item.key]}" for item in action.inputs)
        step("Your inputs are ready", True, shown[:300])
    else:
        step("Your inputs are ready", True, "This test needs no inputs.")

    # 3. the calls
    try:
        calls = _calls(type_name, action, config, values)
    except (ValueError, KeyError) as exc:
        step("Build the request", False, f"The request could not be built: {exc}")
        return result
    if not calls:
        if action.key == "receive":
            path = str(config.get("path") or "")
            ok = bool(path)
            step("Check the receiving path", ok,
                 f"Incoming requests arrive at {path}." if ok
                 else "Set a receiving path on the integration first.")
            result["ok"] = ok
            return result
        step("Build the request", False, "This test has no steps.")
        return result

    caller = transport or live_transport
    pending = list(calls)
    while pending:
        entry = pending.pop(0)
        request = entry["request"]
        started = time.monotonic()
        try:
            answer = caller({**request, "timeout": timeout})
            answer = answer if isinstance(answer, dict) else {"status": 200, "body": answer}
        except Exception as exc:                              # noqa: BLE001 - reported, not raised
            step(entry["name"], False, f"{exc.__class__.__name__}: {exc}")
            return result
        ms = int((time.monotonic() - started) * 1000)
        status = answer.get("status")
        try:
            ok = 200 <= int(status) < 400
        except (TypeError, ValueError):
            ok = False
        detail = _detail(request, answer, ms)
        step(entry["name"], ok, detail, status=status, ms=ms,
             address=request.get("address", ""), answer=_answer_text(answer))
        result["answer"] = _answer_text(answer)
        if not ok:
            return result
        if type_name == "Sage Intacct":
            problem = _intacct_problem(answer.get("body"))
            step("Read the Sage Intacct answer", not problem,
                 problem or _intacct_summary(answer.get("body")))
            if problem:
                return result
        if type_name == "MCP server":
            names = mcp.tool_names(answer.get("body"))
            if names:
                shown = ", ".join(names[:8]) + ("…" if len(names) > 8 else "")
                step("Read the tool list", True, f"{len(names)} tools: {shown}")
        later = entry.get("after")
        if callable(later):
            pending[0:0] = list(later(answer) or [])

    result["ok"] = all(item["ok"] for item in result["steps"])
    return result
