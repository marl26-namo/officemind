"""One small HTTP client for every integration.

It adds the query, the JSON body, the timeout, a few retries for busy services, and
clear errors. A test gives it a fake transport, so no test touches the internet.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from .base import IntegrationTimeout, ServiceError


@dataclass
class HttpResponse:
    status: int
    data: object
    headers: dict
    url: str = ""


class HttpClient:
    """Calls a service. Every integration shares one instance per run."""

    def __init__(self, transport=None, timeout: float = 30, retries: int = 2):
        self.transport = transport
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))

    def request(self, method: str, url: str, *, headers: dict | None = None,
                params: dict | None = None, json_body=None, data=None,
                timeout: float | None = None) -> HttpResponse:
        method = str(method or "GET").upper()
        if params:
            query = urlencode({k: v for k, v in params.items() if v not in (None, "")})
            if query:
                url += ("&" if "?" in url else "?") + query
        send_headers = {"Accept": "application/json", "User-Agent": "OfficeMind",
                        **(headers or {})}
        body = data
        if json_body is not None:
            body = json.dumps(json_body)
            send_headers.setdefault("Content-Type", "application/json")
        elif isinstance(data, (dict, list)):
            body = json.dumps(data)
            send_headers.setdefault("Content-Type", "application/json")

        limit = float(timeout or self.timeout)
        last_error = None
        for attempt in range(self.retries + 1):
            try:
                answer = self._send(method, url, send_headers, body, limit)
            except TimeoutError as exc:
                last_error = IntegrationTimeout(f"{url} did not answer in {limit:g} seconds.")
                if attempt < self.retries:
                    time.sleep(min(0.2 * (2 ** attempt), 2))
                    continue
                raise last_error from exc
            except ConnectionError as exc:
                last_error = ServiceError(str(exc))
                if attempt < self.retries:
                    time.sleep(min(0.2 * (2 ** attempt), 2))
                    continue
                raise last_error from exc
            status = int(answer.get("status") or 0)
            if status in (408, 425, 429, 500, 502, 503, 504) and attempt < self.retries:
                time.sleep(min(0.2 * (2 ** attempt), 2))
                continue
            response = HttpResponse(status, answer.get("body"), answer.get("headers") or {},
                                    str(answer.get("url") or url))
            if status >= 400:
                raise ServiceError(self._message(method, url, response), status, response.data)
            return response
        raise last_error or ServiceError("The service did not answer.")

    def _send(self, method: str, url: str, headers: dict, body, timeout: float) -> dict:
        call = {"kind": "http", "method": method, "url": url, "headers": headers,
                "body": body, "timeout": timeout}
        if self.transport is not None:
            answer = self.transport(call)
        else:
            from ...services.integration_tests import live_transport
            answer = live_transport(call)
        if isinstance(answer, dict):
            return answer
        # A Response-like object (the workflow executor's own transport).
        return {"status": getattr(answer, "status", 0), "body": getattr(answer, "body", None),
                "headers": dict(getattr(answer, "headers", {}) or {})}

    @staticmethod
    def _message(method: str, url: str, response: HttpResponse) -> str:
        body = response.data
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("error_description") or body.get("message")
                         or body.get("error") or "")
            if not detail:
                detail = json.dumps(body)[:200]
        elif body not in (None, ""):
            detail = str(body)[:200]
        hint = ""
        if response.status in (401, 403):
            hint = " Check the connection's sign-in details."
        return (f"{method} {url} returned HTTP {response.status}"
                + (f": {detail}" if detail else ".") + hint)


__all__ = ["HttpClient", "HttpResponse"]
