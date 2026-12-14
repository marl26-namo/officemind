"""REST API: GET, POST, PUT and DELETE on any HTTP service."""
from __future__ import annotations

import base64
import json
from urllib.parse import urljoin

from ..base import ActionError, ActionSpec, CredentialError, InputField, Integration

_PATH = InputField("path", "Path", default="/", help="Added to the base URL of the connection.")
_QUERY = InputField("query", "Query (JSON object)", "json", default="{}")
_HEADERS = InputField("headers", "Extra headers (JSON object)", "json", default="{}")
_BODY = InputField("body", "Body (JSON)", "json", default="{}")


class RestApiIntegration(Integration):
    key = "rest_api"
    name = "REST API"
    description = "Call any HTTP API with GET, POST, PUT or DELETE."
    category = "APIs"
    connection_type = "REST API"
    color = "#34d399"
    glyph = "globe"

    def actions(self) -> tuple:
        return (
            ActionSpec("get", "GET", "Read from the API.", (_PATH, _QUERY, _HEADERS), "response"),
            ActionSpec("post", "POST", "Create something.", (_PATH, _QUERY, _HEADERS, _BODY),
                       "response", changes_data=True),
            ActionSpec("put", "PUT", "Replace something.", (_PATH, _QUERY, _HEADERS, _BODY),
                       "response", changes_data=True),
            ActionSpec("delete", "DELETE", "Remove something.", (_PATH, _QUERY, _HEADERS),
                       "response", changes_data=True),
        )

    def validate_credentials(self, credentials: dict) -> list[str]:
        return [] if str((credentials or {}).get("url") or "").strip() else \
            ["Connect the REST API with its base URL."]

    def authenticate(self, credentials: dict) -> dict:
        if not str((credentials or {}).get("url") or "").strip():
            raise CredentialError("Connect the REST API with its base URL.")
        return dict(credentials or {})

    def execute(self, action, inputs, context, http):
        base = str(context.get("url") or "").strip()
        if not base:
            raise CredentialError("The REST API connection has no base URL.")
        path = str(inputs.get("path") or "/").strip()
        url = path if path.lower().startswith(("http://", "https://")) else \
            urljoin(base.rstrip("/") + "/", path.lstrip("/"))
        headers = self._auth_headers(context)
        extra = inputs.get("headers") or {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except ValueError:
                raise ActionError("The extra headers must be valid JSON.") from None
        headers.update({str(k): str(v) for k, v in (extra or {}).items()})
        query = inputs.get("query") or {}
        if isinstance(query, str):
            try:
                query = json.loads(query)
            except ValueError:
                raise ActionError("The query must be valid JSON.") from None
        method = action.upper()
        body = None
        if method in ("POST", "PUT"):
            body = inputs.get("body")
            if isinstance(body, str):
                try:
                    body = json.loads(body)
                except ValueError:
                    raise ActionError("The body must be valid JSON.") from None
        answer = http.request(method, url, headers=headers, params=query or {}, json_body=body)
        return {"status": answer.status, "url": answer.url, "headers": answer.headers,
                "data": answer.data}

    @staticmethod
    def _auth_headers(credentials: dict) -> dict:
        auth = str(credentials.get("auth") or "None")
        headers = {}
        if auth == "Bearer token" and credentials.get("token"):
            headers["Authorization"] = f"Bearer {credentials['token']}"
        elif auth == "Basic" and credentials.get("username"):
            raw = f"{credentials.get('username', '')}:{credentials.get('password', '')}"
            headers["Authorization"] = "Basic " + base64.b64encode(raw.encode()).decode()
        elif auth == "API key" and credentials.get("api_key"):
            headers[str(credentials.get("header_name") or "X-API-Key")] = str(credentials["api_key"])
        return headers


INTEGRATIONS = (RestApiIntegration(),)
