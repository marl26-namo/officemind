"""MCP Client piece: call the tools of any remote Model Context Protocol server.

This is the Activepieces MCP Client design in Python: one sign-in (server URL
plus an optional bearer token or API key), then three actions:

* **Start a session** - ``initialize`` and ``notifications/initialized``;
* **List the tools** - ``tools/list``;
* **Call a tool** - ``tools/call`` with the tool name and its JSON arguments.

The JSON-RPC messages come from ``app.services.mcp``, and the answers are read
as JSON or as a server-sent event stream, because both are allowed by the
protocol.
"""
from __future__ import annotations

import json

from ...automation.integrations.base import ActionError, ServiceError
from ...services import mcp
from ..core import Action, ActionContext, Auth, Piece, Prop, Property

_ACCEPT = mcp.ACCEPT


class McpAuth(Auth):
    kind = "custom"
    label = "Server URL and sign-in"

    def props(self) -> tuple:
        return (
            Prop("url", "Server URL", "text", True,
                 description="For example https://example.com/mcp"),
            Property.StaticDropdown("Auth", ("None", "Bearer token", "API key"), False,
                                    "None"),
            Prop("token", "Bearer token", "text", False),
            Prop("api_key", "API key", "text", False),
            Prop("header_name", "API key header", "text", False, "X-API-Key"),
        )

    def validate(self, values: dict) -> list[str]:
        values = values or {}
        if not str(values.get("url") or "").strip():
            return ["Enter the MCP server URL."]
        mode = str(values.get("auth") or "None")
        if mode == "Bearer token" and not str(values.get("token") or "").strip():
            return ["Paste the bearer token."]
        if mode == "API key" and not str(values.get("api_key") or "").strip():
            return ["Paste the API key."]
        return []

    def prepare(self, values: dict) -> dict:
        values = dict(values or {})
        mode = str(values.get("auth") or "None")
        token = ""
        if mode in ("Bearer token", "OAuth") and values.get("token"):
            token = f"Bearer {values['token']}"
        extra = {}
        if mode == "API key" and values.get("api_key"):
            extra[str(values.get("header_name") or "X-API-Key")] = str(values["api_key"])
        base = mcp.headers(token=token)
        base.update(extra)
        return {**values, "url": str(values.get("url") or "").strip(),
                "headers": base, "session": "", "version": mcp.PROTOCOL_VERSION}


def _messages(answer) -> list:
    """The JSON messages in one answer, from JSON or from a server-sent stream."""
    body = getattr(answer, "data", answer)
    if isinstance(body, str):
        messages = mcp.sse_payloads(body)
        return messages or [body]
    if isinstance(body, list):
        return body
    return [body] if body is not None else []


def _result(answer) -> dict:
    messages = _messages(answer)
    for message in messages:
        if isinstance(message, dict) and "result" in message:
            return message["result"] if isinstance(message["result"], dict) else {}
        if isinstance(message, dict) and message.get("error"):
            error = message["error"]
            text = error.get("message") if isinstance(error, dict) else str(error)
            raise ServiceError(f"The MCP server refused the request: {text}")
    return {}


def _session(ctx: ActionContext) -> dict:
    """Open one session and return the headers that later calls repeat."""
    url = ctx.value("url")
    if not url:
        raise ActionError("Enter the MCP server URL in the connection.")
    headers = dict(ctx.value("headers") or mcp.headers())
    answer = ctx.http.request("POST", url, headers=headers, json_body=mcp.initialize(1))
    result = _result(answer)
    session = mcp.session_from({"headers": getattr(answer, "headers", {}) or {}})
    version = str(result.get("protocolVersion") or mcp.PROTOCOL_VERSION)
    ready = dict(headers)
    if session:
        ready[mcp.SESSION_HEADER] = session
    ready["MCP-Protocol-Version"] = version
    ctx.http.request("POST", url, headers=ready, json_body=mcp.initialized())
    return {"url": url, "headers": ready, "session": session, "version": version,
            "server": result.get("serverInfo") or {}}


def _call(ctx: ActionContext, body: dict) -> dict:
    opened = _session(ctx)
    answer = ctx.http.request("POST", opened["url"], headers=opened["headers"],
                              json_body=body)
    return {"result": _result(answer), "session": opened["session"],
            "server": opened["server"], "protocol": opened["version"]}


def _start_session(ctx: ActionContext):
    opened = _session(ctx)
    return {"session_id": opened["session"], "protocol": opened["version"],
            "server": opened["server"]}


def _list_tools(ctx: ActionContext):
    answer = _call(ctx, mcp.list_tools(2))
    tools = answer["result"].get("tools") or []
    return {"tools": tools, "names": [str(t.get("name")) for t in tools
                                      if isinstance(t, dict) and t.get("name")],
            "count": len(tools), "session_id": answer["session"]}


def _call_tool(ctx: ActionContext):
    name = str(ctx.props.get("tool") or "").strip()
    if not name:
        raise ActionError("Enter the tool name to call.")
    arguments = ctx.props.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError:
            raise ActionError("The arguments are not valid JSON.") from None
    if not isinstance(arguments, dict):
        raise ActionError("Give the tool arguments as a JSON object.")
    answer = _call(ctx, mcp.call_tool(name, arguments, 2))
    result = answer["result"]
    return {"tool": name, "result": result, "is_error": bool(result.get("isError")),
            "content": result.get("content") or [], "session_id": answer["session"]}


class McpClientPiece(Piece):
    key = "mcp_client"
    name = "MCP Client"
    description = "Call the tools of any remote MCP server, without a model."
    category = "AI"
    color = "#7c3aed"
    glyph = "plug"
    connection_type = "MCP server"
    auth = McpAuth()

    def actions(self) -> tuple:
        return (
            Action("start_session", "Start a session",
                   "Open a session and read the server name and protocol version.",
                   (), _start_session, "session"),
            Action("list_tools", "List the tools",
                   "Read the tools the server offers.", (), _list_tools, "tools"),
            Action("call_tool", "Call a tool",
                   "Call one tool with its JSON arguments.",
                   (Prop("tool", "Tool name", "text", True),
                    Property.Json("Arguments", False, "{}")),
                   _call_tool, "tool_result", changes_data=True),
        )


PIECES = (McpClientPiece(),)
