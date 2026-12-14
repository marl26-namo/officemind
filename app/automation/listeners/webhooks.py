"""The webhook listener: a small HTTP server that starts workflows.

A webhook trigger in a workflow answers one address, for example ``/hooks/orders``.
An external app sends a request to it; OfficeMind saves the request body as the run
input and queues the workflow. The caller gets an answer at once, before any node
runs.

Endpoint shape::

    POST http://127.0.0.1:8766/hooks/orders
    X-Webhook-Token: <the secret set on the trigger>      (only when a secret is set)
    X-Event-Id: 12345                                     (optional, refuses a retry)
    {"order_id": 102, "amount": 50000}

    -> 202 {"ok": true, "run_id": "run_ab12...", "event_id": "ev_...", "matched": 1}

The address may also be ``/hooks/<node id>`` or ``/hooks/<flow id>/<node id>``, so a
path never has to be typed by hand.

Every request is checked before it reaches the queue: the method must be one the
trigger allows, the token must match, the body must be JSON (or form data), and the
body must not be larger than ``max_body``.

Plain Python, no Qt.
"""
from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MAX_BODY = 1_000_000


def _token(headers, query: dict) -> str:
    for name in ("X-Webhook-Token", "X-Api-Key", "Authorization"):
        value = headers.get(name) or ""
        if value:
            return str(value).removeprefix("Bearer ").strip()
    return str(query.get("token") or "").strip()


class WebhookListener:
    """A threaded HTTP server that hands every request to the dispatcher."""

    def __init__(self, registry, dispatcher, *, host: str = "127.0.0.1", port: int = 8766,
                 max_body: int = MAX_BODY):
        self.registry = registry
        self.dispatcher = dispatcher
        self.host = host
        self.max_body = max(1024, int(max_body))
        self._requested_port = int(port)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.error = ""
        self.handled = 0

    # -- life cycle ------------------------------------------------------
    def start(self) -> bool:
        """Start the server. Returns False (and sets ``error``) when the port is busy."""
        if self._server is not None:
            return True
        try:
            listener = self

            class Handler(BaseHTTPRequestHandler):
                server_version = "OfficeMind"

                def log_message(self, *args) -> None:      # keep the console quiet
                    pass

                def _answer(self) -> None:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    body = b""
                    if length > 0:
                        if length > listener.max_body:
                            self.reply(413, {"ok": False, "error": "The request is too large."})
                            return
                        body = self.rfile.read(length)
                    code, payload = listener.handle(
                        self.command, self.path, dict(self.headers), body)
                    self.reply(code, payload)

                def do_GET(self) -> None:
                    self._answer()

                def do_POST(self) -> None:
                    self._answer()

                def do_PUT(self) -> None:
                    self._answer()

                def do_PATCH(self) -> None:
                    self._answer()

                def do_DELETE(self) -> None:
                    self._answer()

                def reply(self, code: int, payload: dict) -> None:
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            self._server = ThreadingHTTPServer((self.host, self._requested_port), Handler)
        except OSError as exc:
            self.error = f"The webhook server did not start: {exc}"
            self._server = None
            return False
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True,
                                        name="officemind-webhooks")
        self._thread.start()
        self.error = ""
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:                # a closed server must not block a stop
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)

    @property
    def port(self) -> int | None:
        if self._server is None:
            return None
        return int(self._server.server_address[1])

    @property
    def running(self) -> bool:
        return self._server is not None

    def url(self, path: str) -> str:
        port = self.port or self._requested_port
        return f"http://{self.host}:{port}{path if str(path).startswith('/') else '/' + str(path)}"

    # -- one request -----------------------------------------------------
    def handle(self, method: str, raw_path: str, headers, body: bytes = b"") -> tuple[int, dict]:
        """Answer one request without a socket, so it is easy to test."""
        self.handled += 1
        url = urlparse(str(raw_path or "/"))
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        method = str(method or "POST").upper()
        subs = self.registry.webhook_for(url.path, method)
        if not subs:
            known = url.path in {str(r) for r in self.registry.routes()}
            if known:
                return 405, {"ok": False, "error": f"{method} is not allowed on this path."}
            return 404, {"ok": False, "error": "No active workflow listens on this path."}
        payload, problem = self._payload(headers or {}, body or b"")
        if problem:
            return 400, {"ok": False, "error": problem}
        token = _token(headers or {}, query)
        for sub in subs:
            secret = str((sub.get("config") or {}).get("secret") or "")
            if secret and not hmac.compare_digest(secret, token):
                return 401, {"ok": False, "error": "The webhook token is not correct."}
        # One workflow per request: a request belongs to one path, and two workflows
        # that share a path each get their own run through the dispatcher.
        event = {"source": "webhook", "path": url.path, "method": method,
                 "payload": payload,
                 "key": str((headers or {}).get("X-Event-Id") or "").strip(),
                 "note": f"{method} {url.path}"}
        result = self.dispatcher.dispatch(event)
        if result.get("reason") == "duplicate":
            return 200, {"ok": True, "duplicate": True, "event_id": result.get("event_id", "")}
        if not result.get("runs"):
            return 202, {"ok": True, "queued": False,
                         "error": result.get("problems") and "; ".join(result["problems"])
                         or "No active workflow matched this request."}
        first = result["runs"][0]
        return 202, {"ok": True, "run_id": first["run_id"], "event_id": result["event_id"],
                     "workflow": first["flow"], "matched": len(result["runs"])}

    def _payload(self, headers, body: bytes) -> tuple[dict, str]:
        text = body.decode("utf-8", "replace").strip()
        if not text:
            return {}, ""
        ctype = str(headers.get("Content-Type") or "").lower()
        if "application/x-www-form-urlencoded" in ctype:
            return {k: v[0] for k, v in parse_qs(text).items()}, ""
        try:
            value = json.loads(text)
        except ValueError:
            if "application/json" in ctype:
                return {}, "The request body is not valid JSON."
            return {"body": text}, ""
        return (value if isinstance(value, dict) else {"data": value}), ""


__all__ = ["WebhookListener", "MAX_BODY"]
