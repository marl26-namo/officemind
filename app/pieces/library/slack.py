"""Slack piece: post messages and read channels with a bot.

Slack answers HTTP 200 even when it refuses, and puts ``"ok": false`` in the
body with an ``error`` name. This piece reads that field and raises one clear
error, so a workflow step fails for the real reason.
"""
from __future__ import annotations

from ...automation.integrations.base import ActionError, ServiceError
from ..core import Action, ActionContext, Piece, Prop, Property, SecretTextAuth

API = "https://slack.com/api"


class SlackAuth(SecretTextAuth):
    def __init__(self):
        super().__init__("token", "Bot token")


def _call(ctx: ActionContext, method: str, payload: dict | None = None, params=None):
    token = str(ctx.value("token") or "").strip()
    if not token:
        raise ActionError("Save the Slack bot token in the connection.")
    answer = ctx.http.request(
        "POST", f"{API}/{method}",
        headers={"Authorization": f"Bearer {token}"},
        json_body=payload or {}, params=params)
    data = answer.data if isinstance(answer.data, dict) else {}
    if not data.get("ok"):
        error = str(data.get("error") or "unknown error")
        raise ServiceError(f"Slack refused {method}: {error}. Check the bot scopes "
                           f"and that the bot is in the channel.")
    return data


def _send_message(ctx: ActionContext):
    channel = str(ctx.props.get("channel") or "").strip()
    text = str(ctx.props.get("text") or "").strip()
    if not channel:
        raise ActionError("Enter the channel name or ID.")
    if not text:
        raise ActionError("Write the message.")
    payload = {"channel": channel, "text": text}
    thread = str(ctx.props.get("thread_ts") or "").strip()
    if thread:
        payload["thread_ts"] = thread
    data = _call(ctx, "chat.postMessage", payload)
    return {"channel": data.get("channel", channel), "ts": data.get("ts", ""),
            "text": text}


def _list_channels(ctx: ActionContext):
    limit = int(ctx.props.get("limit") or 100)
    limit = max(1, min(1000, limit))
    params = {"types": "public_channel,private_channel", "limit": limit,
              "exclude_archived": "true"}
    data = _call(ctx, "conversations.list", {}, params)
    channels = [{"id": c.get("id", ""), "name": c.get("name", ""),
                 "private": bool(c.get("is_private")), "members": c.get("num_members", 0)}
                for c in data.get("channels") or [] if isinstance(c, dict)]
    return {"channels": channels, "count": len(channels)}


class SlackPiece(Piece):
    key = "slack"
    name = "Slack"
    description = "Post messages and read the channels of a Slack workspace."
    category = "Messaging"
    color = "#4a154b"
    glyph = "chat"
    connection_type = "Slack"
    auth = SlackAuth()

    def actions(self) -> tuple:
        return (
            Action("send_message", "Send message",
                   "Post a message to a channel or a thread.",
                   (Prop("channel", "Channel", "text", True,
                         description="The channel name, for example #general, or its ID."),
                    Property.LongText("Text", True),
                    Prop("thread_ts", "Thread timestamp (optional)", "text")),
                   _send_message, "message", changes_data=True),
            Action("list_channels", "List channels",
                   "Read the public and private channels the bot can see.",
                   (Property.Number("Limit", False, "", 100),),
                   _list_channels, "channels"),
        )


PIECES = (SlackPiece(),)
