"""Gmail: send, read and search email."""
from __future__ import annotations

import base64
from email.mime.text import MIMEText

from ..base import ActionError, ActionSpec, InputField
from .google import GoogleIntegration

_SEND = (
    InputField("to", "To", required=True, help="One address, or several separated by commas."),
    InputField("subject", "Subject"),
    InputField("body", "Message", "textarea", required=True),
    InputField("cc", "Cc (optional)"),
    InputField("html", "Send as HTML", "boolean", default=False),
)
_READ = (
    InputField("message_id", "Message ID (optional)", help="Empty reads the newest message."),
    InputField("query", "Search text (optional)", help="Same as the Gmail search box."),
    InputField("limit", "How many messages", "number", default=5),
)
_SEARCH = (
    InputField("query", "Search text", required=True,
               help="For example from:ann@example.com has:attachment newer_than:7d"),
    InputField("limit", "How many messages", "number", default=10),
)


def _header(payload: dict, name: str) -> str:
    for item in (payload.get("headers") or []):
        if str(item.get("name", "")).lower() == name.lower():
            return str(item.get("value") or "")
    return ""


def _message(raw: dict) -> dict:
    payload = raw.get("payload") or {}
    return {
        "id": raw.get("id", ""),
        "thread_id": raw.get("threadId", ""),
        "snippet": raw.get("snippet", ""),
        "label_ids": raw.get("labelIds") or [],
        "from": _header(payload, "From"),
        "to": _header(payload, "To"),
        "subject": _header(payload, "Subject"),
        "date": _header(payload, "Date"),
    }


class GmailIntegration(GoogleIntegration):
    key = "gmail"
    name = "Gmail"
    description = "Send, read and search email in a Gmail account."
    category = "Email"
    connection_type = "Gmail"
    color = "#ea4335"
    glyph = "mail"

    def actions(self) -> tuple:
        return (
            ActionSpec("send", "Send email", "Send one email.", _SEND, "sent"),
            ActionSpec("read", "Read emails", "Read the newest message or one by ID.",
                       _READ, "messages"),
            ActionSpec("search", "Search emails", "Search with the Gmail search syntax.",
                       _SEARCH, "messages"),
        )

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        if action == "send":
            message = MIMEText(inputs.get("body", ""), "html" if inputs.get("html") else "plain",
                               "utf-8")
            message["To"] = inputs.get("to", "")
            message["Subject"] = inputs.get("subject", "")
            if inputs.get("cc"):
                message["Cc"] = inputs["cc"]
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
            answer = self.call(http, "POST", "/gmail/v1/users/me/messages/send", token,
                               json_body={"raw": raw})
            data = answer.data if isinstance(answer.data, dict) else {}
            return {"id": data.get("id", ""), "thread_id": data.get("threadId", ""),
                    "labels": data.get("labelIds") or []}
        limit = max(1, min(100, int(inputs.get("limit") or 5)))
        if action == "read" and inputs.get("message_id"):
            answer = self.call(http, "GET",
                               f"/gmail/v1/users/me/messages/{inputs['message_id']}",
                               token, params={"format": "metadata"})
            return {"messages": [_message(answer.data or {})], "count": 1}
        params = {"maxResults": limit}
        query = inputs.get("query") or ""
        if query:
            params["q"] = query
        answer = self.call(http, "GET", "/gmail/v1/users/me/messages", token, params=params)
        found = (answer.data or {}).get("messages") or []
        messages = []
        for item in found[:limit]:
            one = self.call(http, "GET", f"/gmail/v1/users/me/messages/{item['id']}", token,
                            params={"format": "metadata"})
            messages.append(_message(one.data or {"id": item.get("id", "")}))
        return {"messages": messages, "count": len(messages)}


INTEGRATIONS = (GmailIntegration(),)
