"""Telegram: send messages and read updates with a bot."""
from __future__ import annotations

from ..base import ActionError, ActionSpec, CredentialError, InputField, Integration

_SEND = (
    InputField("chat_id", "Chat ID", help="Empty uses the chat ID saved in the connection."),
    InputField("text", "Message", "textarea", required=True),
    InputField("silent", "Send without sound", "boolean", default=False),
)
_UPDATES = (InputField("limit", "How many updates", "number", default=10),)


class TelegramIntegration(Integration):
    key = "telegram"
    name = "Telegram"
    description = "Send Telegram messages with a bot."
    category = "Messaging"
    connection_type = "Telegram"
    color = "#229ed9"
    glyph = "send"

    def actions(self) -> tuple:
        return (
            ActionSpec("send", "Send message", "Send one message to a chat.", _SEND, "message",
                       changes_data=True),
            ActionSpec("updates", "Get updates", "Read the newest messages to the bot.",
                       _UPDATES, "updates"),
        )

    @staticmethod
    def _token(credentials: dict) -> str:
        return str((credentials or {}).get("bot_token")
                   or (credentials or {}).get("token")
                   or (credentials or {}).get("api_key") or "").strip()

    def validate_credentials(self, credentials: dict) -> list[str]:
        return [] if self._token(credentials) else ["Connect Telegram with the bot token."]

    def authenticate(self, credentials: dict) -> dict:
        token = self._token(credentials)
        if not token:
            raise CredentialError("Connect Telegram with the bot token.")
        return {**credentials, "token": token,
                "chat_id": str(credentials.get("chat_id") or "").strip()}

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        base = f"https://api.telegram.org/bot{token}"
        if action == "updates":
            limit = max(1, min(100, int(inputs.get("limit") or 10)))
            answer = http.request("GET", f"{base}/getUpdates", params={"limit": limit})
            data = answer.data if isinstance(answer.data, dict) else {}
            return {"updates": data.get("result") or []}
        chat_id = inputs.get("chat_id") or context.get("chat_id")
        if not chat_id:
            raise ActionError("Enter the chat ID, or save it in the connection.")
        answer = http.request("POST", f"{base}/sendMessage",
                              json_body={"chat_id": chat_id, "text": inputs["text"],
                                         "disable_notification": bool(inputs.get("silent"))})
        data = answer.data if isinstance(answer.data, dict) else {}
        result = data.get("result") or {}
        return {"message_id": result.get("message_id", ""), "chat": result.get("chat") or {},
                "text": result.get("text", "")}


INTEGRATIONS = (TelegramIntegration(),)
