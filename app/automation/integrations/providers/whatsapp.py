"""WhatsApp: send text and template messages through the Cloud API."""
from __future__ import annotations

from ..base import ActionSpec, CredentialError, InputField, Integration

_SEND = (
    InputField("to", "To", required=True, help="Phone number with country code, for example 265888123456."),
    InputField("message", "Message", "textarea", required=True),
)
_TEMPLATE = (
    InputField("to", "To", required=True),
    InputField("template", "Template name", required=True),
    InputField("language", "Template language", default="en_US"),
)


class WhatsAppIntegration(Integration):
    key = "whatsapp"
    name = "WhatsApp"
    description = "Send WhatsApp messages through the WhatsApp Cloud API."
    category = "Messaging"
    connection_type = "Messaging channel"
    color = "#25d366"
    glyph = "chat"

    def actions(self) -> tuple:
        return (
            ActionSpec("send", "Send message", "Send one text message.", _SEND, "message",
                       changes_data=True),
            ActionSpec("template", "Send template", "Send a template message.", _TEMPLATE,
                       "message", changes_data=True),
        )

    def validate_credentials(self, credentials: dict) -> list[str]:
        values = credentials or {}
        token = str(values.get("token") or values.get("api_key") or "").strip()
        url = str(values.get("url") or "").strip()
        sender = str(values.get("sender_id") or values.get("phone_id") or "").strip()
        if not token:
            return ["Connect WhatsApp with an access token in the connection."]
        if not url and not sender:
            return ["Connect WhatsApp with the send URL or the phone number ID."]
        return []

    def authenticate(self, credentials: dict) -> dict:
        problems = self.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        values = dict(credentials or {})
        values["token"] = str(values.get("token") or values.get("api_key") or "").strip()
        return values

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        url = str(context.get("url") or "").strip()
        if not url:
            phone = str(context.get("sender_id") or context.get("phone_id") or "").strip()
            if not phone:
                raise CredentialError("The WhatsApp connection has no phone number ID.")
            url = f"https://graph.facebook.com/v20.0/{phone}/messages"
        headers = {"Authorization": f"Bearer {token}"}
        if action == "template":
            body = {"messaging_product": "whatsapp", "to": inputs["to"], "type": "template",
                    "template": {"name": inputs["template"],
                                 "language": {"code": inputs.get("language") or "en_US"}}}
        else:
            body = {"messaging_product": "whatsapp", "to": inputs["to"], "type": "text",
                    "text": {"body": inputs["message"]}}
        answer = http.request("POST", url, headers=headers, json_body=body)
        data = answer.data if isinstance(answer.data, dict) else {}
        messages = data.get("messages") or []
        return {"message_id": (messages[0] or {}).get("id", "") if messages else "",
                "to": inputs["to"], "answer": data}


INTEGRATIONS = (WhatsAppIntegration(),)
