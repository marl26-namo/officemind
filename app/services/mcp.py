"""Model Context Protocol (MCP) over HTTP, in plain Python.

A remote MCP server speaks JSON-RPC 2.0 over HTTP. One session is:

1. ``initialize`` — the server answers with its name, version and usually a
   session id in the ``Mcp-Session-Id`` header;
2. ``notifications/initialized`` — a short note that the client is ready;
3. ``tools/list`` or ``tools/call`` — later requests repeat the session id.

Google's Sheets MCP server (``https://sheetsmcp.googleapis.com/mcp/v1``) rejects
a tool request that skips the first steps, so the tests always start a session
first. Answers arrive either as JSON or as a server-sent event stream; both are
read here. No Qt, so the whole thing can be tested headless.
"""
from __future__ import annotations

import json

PROTOCOL_VERSION = "2025-06-18"
ACCEPT = "application/json, text/event-stream"
SESSION_HEADER = "Mcp-Session-Id"


# ------------------------------------------------------------------- headers
def headers(token: str = "", session: str = "", version: str = "") -> dict:
    """The headers one MCP request needs. ``token`` is a full ``Bearer …`` value."""
    out = {"Accept": ACCEPT, "Content-Type": "application/json"}
    if token:
        out["Authorization"] = token
    if session:
        out[SESSION_HEADER] = session
    if version:
        out["MCP-Protocol-Version"] = version
    return out


# ------------------------------------------------------------------- methods
def request(method: str, params=None, request_id=1) -> dict:
    """One JSON-RPC message. No ``id`` means a notification (no answer is sent)."""
    body: dict = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        body["id"] = request_id
    if params is not None:
        body["params"] = params
    return body


def initialize(request_id=1) -> dict:
    return request("initialize", {
        "protocolVersion": PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "OfficeMind", "version": "1"},
    }, request_id)


def initialized() -> dict:
    """The notification a client sends after the initialize answer."""
    return request("notifications/initialized", None, None)


def list_tools(request_id=2) -> dict:
    return request("tools/list", {}, request_id)


def call_tool(name: str, arguments: dict | None = None, request_id=2) -> dict:
    return request("tools/call", {"name": name, "arguments": arguments or {}}, request_id)


# ------------------------------------------------------------------- answers
def session_from(answer: dict) -> str:
    """The session id the server sent back, or an empty string."""
    headers = (answer or {}).get("headers") or {}
    for key, value in headers.items():
        if str(key).lower() == SESSION_HEADER.lower():
            return str(value)
    return ""


def version_from(answer: dict, fallback: str = PROTOCOL_VERSION) -> str:
    """The protocol version the server agreed on."""
    body = (answer or {}).get("body")
    if isinstance(body, dict):
        result = body.get("result")
        if isinstance(result, dict) and result.get("protocolVersion"):
            return str(result["protocolVersion"])
    return fallback


def tool_names(body) -> list[str]:
    """The tool names in a ``tools/list`` answer."""
    if not isinstance(body, dict):
        return []
    result = body.get("result")
    tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(tools, list):
        return []
    return [str(tool.get("name")) for tool in tools
            if isinstance(tool, dict) and tool.get("name")]


def tool_arguments(text) -> dict:
    """The arguments of a tool call: a JSON object typed by the person."""
    raw = (text or "").strip() or "{}"
    try:
        arguments = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"The arguments are not valid JSON: {exc}") from exc
    if not isinstance(arguments, dict):
        raise ValueError('Give the arguments as a JSON object, for example '
                         '{"spreadsheet_id": "abc123"}.')
    return arguments


def sse_payloads(text: str) -> list:
    """Every JSON message inside a server-sent event stream, in order."""
    payloads, block = [], []
    for line in (text or "").splitlines():
        if not line.strip():
            if block:
                payloads.append("\n".join(block))
                block = []
            continue
        if line.startswith("data:"):
            block.append(line[5:].lstrip())
    if block:
        payloads.append("\n".join(block))
    out = []
    for payload in payloads:
        try:
            out.append(json.loads(payload))
        except ValueError:
            continue
    return out


__all__ = [
    "ACCEPT", "PROTOCOL_VERSION", "SESSION_HEADER", "call_tool", "headers",
    "initialize", "initialized", "list_tools", "request", "session_from",
    "sse_payloads", "tool_arguments", "tool_names", "version_from",
]
