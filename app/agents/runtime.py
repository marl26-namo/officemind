"""Background service for the central workstation: webhook server, mail poller, dispatcher."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import channels
from .engine import Engine
from .store import OrgStore

MAX_BODY = 1_000_000


def make_webhook_handler(runtime: "AgentRuntime"):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OfficeMind"

        def log_message(self, *args) -> None:  # keep the console quiet
            pass

        def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path != "/webhook/whatsapp":
                return self._send(404)
            params = {k: v[0] for k, v in parse_qs(url.query).items()}
            challenge = channels.verify_whatsapp_challenge(
                params, runtime.cfg.secrets.get("whatsapp_verify_token", ""))
            if challenge is None:
                return self._send(403)
            self._send(200, challenge.encode())

        def do_POST(self) -> None:
            if urlparse(self.path).path != "/webhook/whatsapp":
                return self._send(404)
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413)
            body = self.rfile.read(length)
            secret = runtime.cfg.secrets.get("whatsapp_app_secret", "")
            if not channels.verify_whatsapp_signature(body, self.headers.get("X-Hub-Signature-256", ""), secret):
                runtime.store.audit("system", "webhook_bad_signature")
                return self._send(403)
            try:
                for inbound in channels.parse_whatsapp_payload(json.loads(body)):
                    runtime.engine.handle_inbound(inbound)
            except (ValueError, KeyError, AttributeError):
                runtime.store.audit("system", "webhook_bad_payload")
            self._send(200, b"ok")  # always 200 once authenticated, or Meta retries forever

    return Handler


class AgentRuntime:
    def __init__(self, store: OrgStore, cfg: channels.ChannelConfig, engine: Engine | None = None):
        self.store, self.cfg = store, cfg
        self.engine = engine or Engine(store)
        self.dispatcher = channels.Dispatcher(
            store,
            (lambda to, subj, body, files: channels.send_email_smtp(cfg, to, subj, body, files))
            if cfg.can_send_email else None,
            (lambda to, body: channels.send_via_integration(cfg.messaging_integration_id, to, body))
            if cfg.can_use_custom_messaging else
            (lambda to, body: channels.send_whatsapp_cloud(cfg, to, body)) if cfg.can_use_whatsapp else None)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._server: ThreadingHTTPServer | None = None
        self.status: dict[str, Any] = {"running": False, "last_error": "", "mail_polled": 0,
                                       "sent": 0, "failed": 0}

    @property
    def port(self) -> int | None:
        return self._server.server_address[1] if self._server else None

    def start(self) -> None:
        if self.status["running"]:
            return
        self._stop.clear()
        if self.cfg.can_use_whatsapp and self.cfg.secrets.get("whatsapp_app_secret"):
            self._server = ThreadingHTTPServer((self.cfg.webhook_host, self.cfg.webhook_port),
                                               make_webhook_handler(self))
            self._spawn(self._server.serve_forever)
        self._spawn(self._dispatch_loop)
        if self.cfg.can_receive_email:
            self._spawn(self._mail_loop)
        self.status["running"] = True
        self.store.audit("system", "service_started")

    def stop(self) -> None:
        self._stop.set()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        for t in self._threads:
            t.join(timeout=5)
        self._threads.clear()
        self.status["running"] = False
        self.store.audit("system", "service_stopped")

    def _spawn(self, target) -> None:
        t = threading.Thread(target=target, daemon=True)
        t.start()
        self._threads.append(t)

    def _dispatch_loop(self) -> None:
        while not self._stop.wait(5):
            try:
                sent, failed = self.dispatcher.flush()
                self.status["sent"] += sent
                self.status["failed"] += failed
                self.engine.expire_stale()
            except Exception as exc:
                self.status["last_error"] = f"dispatch: {exc}"

    def _mail_loop(self) -> None:
        while not self._stop.wait(30):
            try:
                self.status["mail_polled"] += channels.poll_imap(self.cfg, self.engine.handle_inbound, self.store)
            except Exception as exc:
                self.status["last_error"] = f"mail: {exc}"


def main() -> None:  # python -m app.agents.runtime <db path>
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "officemind_agents.db"
    store = OrgStore(path)
    runtime = AgentRuntime(store, channels.ChannelConfig.load(store))
    runtime.start()
    print(f"OfficeMind agents running (database: {path}). Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        runtime.stop()


if __name__ == "__main__":
    main()
