"""MCP Server piece: expose a workflow as a tool of an MCP server.

The design matches Activepieces' MCP piece:

* a **trigger** that fires when an MCP client calls a tool;
* an **action** that sends the answer back to that client.

OfficeMind keeps the declaration here, so a workflow can be marked as a tool
and an MCP client sees it through the same piece. The HTTP endpoint that
serves ``initialize`` / ``tools/list`` / ``tools/call`` is the next step; this
piece is the part the flow side uses.
"""
from __future__ import annotations

from ..core import Action, ActionContext, ActionError, NoneAuth, Piece, Prop, Property, Trigger


def _reply(ctx: ActionContext):
    text = str(ctx.props.get("message") or "").strip()
    if not text:
        raise ActionError("Write the answer to send back.")
    return {"content": [{"type": "text", "text": text}]}


def _on_tool_call(ctx: ActionContext):
    """Receives one tools/call request: the tool name and its arguments."""
    return {"tool": str(ctx.props.get("tool") or ""),
            "arguments": ctx.props.get("arguments") or {},
            "request_id": ctx.props.get("request_id") or ""}


class McpServerPiece(Piece):
    key = "mcp_server"
    name = "MCP Server"
    description = "Let any MCP client call this workflow as a tool."
    category = "AI"
    color = "#7c3aed"
    glyph = "plug"
    auth = NoneAuth()
    engine_visible = False        # needs the MCP endpoint, not a saved connection

    def actions(self) -> tuple:
        return (
            Action("reply_to_client", "Reply to MCP client",
                   "Send the answer of this run back to the MCP client.",
                   (Prop("message", "Answer", "textarea", True),),
                   _reply, "reply"),
        )

    def triggers(self) -> tuple:
        return (
            Trigger("mcp_tool_call", "MCP tool call",
                    "Start the workflow when an MCP client calls its tool.",
                    "webhook",
                    (Prop("tool", "Tool name", "text", False),
                     Property.Json("Arguments", False, "{}"),
                     Prop("request_id", "Request id", "text", False)),
                    event="mcp_tool_call"),
        )


PIECES = (McpServerPiece(),)
