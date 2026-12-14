"""Airtel Money and TNM Mpamba: collect money, send money and check a payment."""
from __future__ import annotations

from ..base import ActionError, ActionSpec, AuthError, CredentialError, InputField, Integration

_COLLECT = (
    InputField("amount", "Amount", "number", required=True),
    InputField("phone", "Phone number", required=True, help="For example 0991234567."),
    InputField("reference", "Your reference", required=True, default="INV-0001"),
    InputField("currency", "Currency", default="MWK"),
    InputField("country", "Country", default="MW"),
)
_PAYOUT = _COLLECT + (InputField("pin", "Wallet PIN (when the provider asks for it)"),)
_STATUS = (InputField("payment_id", "Payment ID or reference", required=True),)


class _MobileMoneyIntegration(Integration):
    connection_type = "Mobile money"
    category = "Mobile Money"
    collect_path = "/merchant/v1/payments/"
    payout_path = "/standard/v1/payments/"
    status_path = "/standard/v1/payments/{id}"
    token_path = "/auth/oauth2/token"

    def actions(self) -> tuple:
        return (
            ActionSpec("collect", "Collect payment", "Ask a customer to pay.",
                       _COLLECT, "payment", changes_data=True),
            ActionSpec("payout", "Send money", "Pay money out to a wallet.",
                       _PAYOUT, "payment", changes_data=True),
            ActionSpec("status", "Check status", "Read one payment.", _STATUS, "payment"),
        )

    def validate_credentials(self, credentials: dict) -> list[str]:
        values = credentials or {}
        problems = []
        if not str(values.get("url") or "").strip():
            problems.append(f"Connect {self.name} with its API base URL.")
        if not str(values.get("merchant_id") or "").strip():
            problems.append(f"Connect {self.name} with the merchant or shortcode ID.")
        if not str(values.get("token") or values.get("api_key") or "").strip():
            problems.append(f"Connect {self.name} with its API key.")
        return problems

    def authenticate(self, credentials: dict) -> dict:
        problems = self.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        return dict(credentials or {})

    def _token(self, context: dict, http) -> str:
        token = str(context.get("token") or "").strip()
        if token:
            return token
        base = str(context.get("url") or "").rstrip("/")
        body = {"client_id": context.get("merchant_id") or context.get("api_key", ""),
                "client_secret": context.get("api_secret") or context.get("api_key", ""),
                "grant_type": "client_credentials"}
        try:
            answer = http.request("POST", base + self.token_path, json_body=body)
        except Exception as exc:                        # noqa: BLE001 - shown as a sign-in error
            raise AuthError(f"{self.name} refused the sign-in: {exc}") from exc
        data = answer.data if isinstance(answer.data, dict) else {}
        token = str(data.get("access_token") or (data.get("data") or {}).get("access_token") or "")
        if not token:
            raise AuthError(f"{self.name} did not return an access token. Check the API key "
                            f"and the merchant ID in the connection.")
        return token

    def execute(self, action, inputs, context, http):
        base = str(context.get("url") or "").rstrip("/")
        if not base:
            raise CredentialError(f"The {self.name} connection has no API base URL.")
        token = self._token(context, http)
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "X-Country": inputs.get("country") or "MW",
                   "X-Currency": inputs.get("currency") or "MWK"}
        currency, country = inputs.get("currency") or "MWK", inputs.get("country") or "MW"
        if action == "status":
            path = self.status_path.format(id=inputs["payment_id"])
            answer = http.request("GET", base + path, headers=headers)
            return {"data": answer.data, "status": answer.status}
        amount = float(inputs.get("amount") or 0)
        if amount <= 0:
            raise ActionError("Enter an amount greater than zero.")
        body = {
            "reference": inputs.get("reference", ""),
            "subscriber": {"country": country, "currency": currency,
                           "msisdn": str(inputs.get("phone") or "")},
            "transaction": {"amount": amount, "country": country, "currency": currency,
                            "id": inputs.get("reference", "")},
        }
        if action == "payout":
            body["payee"] = body.pop("subscriber")
            body["pin"] = inputs.get("pin") or context.get("api_secret") or ""
        path = self.collect_path if action == "collect" else self.payout_path
        answer = http.request("POST", base + path, headers=headers, json_body=body)
        data = answer.data if isinstance(answer.data, dict) else {}
        inner = data.get("data") or {}
        transaction = inner.get("transaction") or {}
        return {"payment_id": transaction.get("id") or data.get("id") or "",
                "status": inner.get("status") or transaction.get("status") or "",
                "answer": data}


class AirtelMoneyIntegration(_MobileMoneyIntegration):
    key = "airtel_money"
    name = "Airtel Money"
    description = "Collect and send money through Airtel Money."
    color = "#e40000"
    glyph = "card"


class TNMMpambaIntegration(_MobileMoneyIntegration):
    key = "tnm_mpamba"
    name = "TNM Mpamba"
    description = "Collect and send money through TNM Mpamba."
    color = "#0f9d58"
    glyph = "card"
    collect_path = "/payments/collect"
    payout_path = "/payments/payout"
    status_path = "/payments/{id}"
    token_path = "/auth/token"


INTEGRATIONS = (AirtelMoneyIntegration(), TNMMpambaIntegration())
