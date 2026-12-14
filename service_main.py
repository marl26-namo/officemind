"""OfficeMind Service: the engine that runs with no window open.

It owns the scheduler ticks, the worker queue, the approval clock, the answer
links and the online sync, so a workflow keeps running after the window closes
and after a reboot. The window talks to it through a local API on 127.0.0.1 with
a token.

This file never imports PySide6.

    python service_main.py --workspace "C:/path/to/Project"
    python service_main.py --workspace "C:/path/to/Project" --save-key
    python service_main.py --workspace "C:/path/to/Project" --status
    python service_main.py --workspace "C:/path/to/Project" --stop
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
import threading
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.services import approval_links, approval_online, approval_sync, service_api, service_key
from app.services.auto_runner import AutoRunner
from app.services.workspace import Workspace, WorkspaceError

INTERVAL_SECONDS = 20.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _logger(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("officemind.service")
    logger.setLevel(logging.INFO)
    for old in list(logger.handlers):       # a second service in this process
        logger.removeHandler(old)
        old.close()
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=5,
                                      encoding="utf-8")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    except OSError:                       # a log problem must not stop the service
        pass
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)
    return logger


class Service:
    """The engine of one workspace, plus its local API."""

    def __init__(self, workspace, *, host: str = "127.0.0.1", port: int = 0,
                 interval: float = INTERVAL_SECONDS, log_path: Path | None = None):
        self.workspace = workspace
        self.host = host or "127.0.0.1"
        self.port = int(port or 0)
        self.interval = max(1.0, float(interval))
        self.token = service_api.ensure_token(workspace)
        self.started = _now()
        self.ticks = 0
        self.last_tick = ""
        self.last_result: dict = {}
        self.manager = None
        self.automation = None
        self.answers = None
        self.error = ""
        self._server = None
        self._thread = None
        self._stop = threading.Event()
        self._owns_lock = False
        folder = Path(workspace.folder("settings"))
        self.log = _logger(Path(log_path) if log_path else folder / "service.log")

    # -- life cycle -------------------------------------------------------
    def start(self) -> bool:
        """Take the workspace and start the engine. False when another service has it."""
        if not self._claim():
            return False
        try:
            from app.automation.platform import Environment
            from app.automation.runtime import ExecutionManager

            self.manager = ExecutionManager(
                self.workspace, workers=2,
                environment=Environment(self.workspace).run_values).start()
        except Exception as exc:          # noqa: BLE001 - the clock still runs
            self.manager = None
            self.log.warning("The worker queue did not start: %s", exc)
        try:
            from app.automation.listeners import AutomationService

            self.automation = AutomationService(self.workspace, self.manager).start()
        except Exception as exc:          # noqa: BLE001 - webhooks and mail still rest
            self.automation = None
            self.log.warning("The listeners did not start: %s", exc)
        address = approval_links.answer_for_workspace(self.workspace)
        if address and not address.lower().startswith("https://"):
            self.answers = approval_links.AnswerServer(self.workspace, address,
                                                       on_answer=self.tick_soon)
            if not self.answers.start():
                self.log.warning(self.answers.error)
                self.answers = None
        try:
            self._server = ThreadingHTTPServer((self.host, self.port), self._handler())
        except OSError as exc:
            self.error = f"The local API cannot use port {self.port}: {exc}"
            self.log.error(self.error)
            self.stop()                    # the lock is ours, so stop removes it
            return False
        self.port = int(self._server.server_address[1])
        service_api.write_lock(self.workspace, self.port)
        self._owns_lock = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._thread = threading.Thread(target=self._loop, name="officemind-ticks",
                                        daemon=True)
        self._thread.start()
        self.log.info("Service started on http://%s:%s for %s",
                      self.host, self.port, getattr(self.workspace, "path", ""))
        return True

    def _claim(self) -> bool:
        existing = service_api.read_lock(self.workspace)
        if existing and service_api.is_pid_alive(int(existing.get("pid") or 0)):
            self.error = (f"OfficeMind Service is already running for this workspace "
                          f"(pid {existing.get('pid')}, port {existing.get('port')}).")
            return False
        service_api.write_lock(self.workspace, self.port)
        self._owns_lock = True
        return True

    def stop(self) -> None:
        self._stop.set()
        if self.answers is not None:
            try:
                self.answers.stop()
            except Exception:             # noqa: BLE001 - stopping must finish
                pass
            self.answers = None
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:             # noqa: BLE001
                pass
            self._server = None
        if self.automation is not None:
            try:
                self.automation.stop()
            except Exception:             # noqa: BLE001
                pass
            self.automation = None
        if self.manager is not None:
            try:
                self.manager.close()
            except Exception:             # noqa: BLE001
                pass
            self.manager = None
        if self._owns_lock:
            service_api.clear_lock(self.workspace)
            self._owns_lock = False
        self.log.info("Service stopped.")
        for handler in list(self.log.handlers):
            self.log.removeHandler(handler)
            handler.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:      # noqa: BLE001 - the clock keeps going
                self.log.exception("A tick failed: %s", exc)
            if self._stop.wait(self.interval):
                return

    # -- work -------------------------------------------------------------
    def tick(self) -> dict:
        """One tick: approvals, inbox, due workflows, then the next step."""
        from app.agents import channels

        runner = AutoRunner(self.workspace,
                            mail=channels.load_from_workspace(self.workspace))
        result = runner.tick()
        self.ticks += 1
        self.last_tick = _now()
        self.last_result = {
            "ran": [item.get("flow") or item.get("flow_id") for item in result.get("ran") or []],
            "notes": len(result.get("notes") or []),
            "errors": list(result.get("errors") or []),
        }
        for error in result.get("errors") or []:
            self.log.warning("Tick: %s", error)
        return result

    def tick_soon(self) -> None:
        """A link was answered: tick now, away from the request thread."""
        threading.Thread(target=self._safe_tick, daemon=True).start()

    def _safe_tick(self) -> None:
        try:
            self.tick()
        except Exception as exc:          # noqa: BLE001
            self.log.warning("A tick after an answer failed: %s", exc)

    def _flow(self, flow_id: str) -> dict | None:
        for stem in self.workspace.flow_stems():
            try:
                flow = self.workspace.load_flow(stem)
            except Exception:             # noqa: BLE001 - one bad file must not stop the rest
                continue
            if isinstance(flow, dict) and str(flow.get("id") or "") == str(flow_id or ""):
                return flow
        return None

    # -- the API ----------------------------------------------------------
    def status(self) -> dict:
        from app.services.approvals import ApprovalStore

        try:
            pending = len(ApprovalStore(self.workspace).pending())
        except Exception:                 # noqa: BLE001 - the status must answer
            pending = 0
        workers = []
        if self.manager is not None:
            try:
                workers = self.manager.store.workers()
            except Exception:             # noqa: BLE001
                workers = []
        return {"ok": True, "pid": os.getpid(),
                "workspace": str(getattr(self.workspace, "path", "")),
                "started": self.started, "ticks": self.ticks,
                "last_tick": self.last_tick, "interval": self.interval,
                "pending_approvals": pending, "workers": workers,
                "answers": self.answers is not None,
                "last_result": self.last_result}

    def approvals(self) -> list[dict]:
        from app.services.approvals import ApprovalStore

        out = []
        for record in ApprovalStore(self.workspace).pending():
            steps = record.get("steps") or []
            out.append({
                "id": record.get("id"), "title": record.get("title"),
                "flow": record.get("flow"), "status": record.get("status"),
                "due": record.get("due"), "mode": record.get("mode"),
                "approvers": [str(s.get("employee") or s.get("email") or "")
                              for s in steps]})
        return out

    def handle(self, method: str, path: str, query: dict, body: dict | None,
               token: str = "") -> tuple[int, dict]:
        """One API call. The window and the tests both use this."""
        if path == "/api/health":
            return 200, {"ok": True, "service": "officemind"}
        if not secrets.compare_digest(str(token or ""), self.token):
            return 401, {"error": "Wrong service token."}
        body = body or {}
        if method == "GET" and path == "/api/status":
            return 200, self.status()
        if method == "GET" and path == "/api/approvals":
            return 200, {"approvals": self.approvals()}
        if method == "POST" and path == "/api/approvals/decide":
            from app.services.approvals import ApprovalStore

            try:
                record = ApprovalStore(self.workspace).decide(
                    str(body.get("id") or ""), "", bool(body.get("approve")),
                    comment=str(body.get("comment") or "Decided through the service"),
                    any_pending=True)
            except KeyError:
                return 404, {"error": "This approval is not in the project."}
            except ValueError as exc:
                return 409, {"error": str(exc)}
            self.tick_soon()
            return 200, {"ok": True, "approval": record}
        if method == "POST" and path == "/api/runs":
            flow = self._flow(str(body.get("flow_id") or ""))
            if flow is None:
                return 404, {"error": "This workflow is not in the project."}
            if self.manager is None:
                return 503, {"error": "The worker queue is not running."}
            run_id = self.manager.enqueue(flow, mode="manual")
            return 200, {"ok": True, "run_id": run_id}
        if method == "POST" and path == "/api/runs/cancel":
            if self.manager is None:
                return 503, {"error": "The worker queue is not running."}
            done = self.manager.cancel(str(body.get("run_id") or ""))
            return 200, {"ok": bool(done)}
        if method == "POST" and path == "/api/tick":
            return 200, {"ok": True, "result": self.tick()}
        if method == "POST" and path == "/api/sync":
            base = approval_online.base_url(self.workspace)
            if not base:
                return 400, {"error": "No online address is saved on the Database step."}
            try:
                return 200, {"ok": True, "report": approval_sync.sync(self.workspace, base)}
            except Exception as exc:      # noqa: BLE001 - shown in the window
                return 502, {"error": str(exc)}
        if method == "POST" and path == "/api/reload":
            return 200, {"ok": True, "note": "The service reads the project at every tick."}
        if method == "POST" and path == "/api/shutdown":
            threading.Timer(0.2, self.stop).start()
            return 200, {"ok": True, "note": "The service is stopping."}
        return 404, {"error": "No such route."}

    def _handler(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, data: dict) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> dict:
                length = int(self.headers.get("Content-Length") or 0)
                if not length:
                    return {}
                try:
                    return json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return {}

            def _token(self) -> str:
                sent = str(self.headers.get("Authorization") or "")
                return sent[7:].strip() if sent.lower().startswith("bearer ") else ""

            def do_GET(self):                  # noqa: N802 - the name is fixed
                parsed = urllib.parse.urlsplit(self.path)
                code, data = owner.handle("GET", parsed.path,
                                          urllib.parse.parse_qs(parsed.query), None,
                                          self._token())
                self._send(code, data)

            def do_POST(self):                 # noqa: N802 - the name is fixed
                parsed = urllib.parse.urlsplit(self.path)
                code, data = owner.handle("POST", parsed.path,
                                          urllib.parse.parse_qs(parsed.query),
                                          self._body(), self._token())
                self._send(code, data)

            def log_message(self, *_args):
                pass                           # the service log has the useful lines

        return Handler


# -------------------------------------------------------------------- command line
def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OfficeMind Service (no window).")
    parser.add_argument("--workspace", required=True, help="The project folder.")
    parser.add_argument("--port", type=int, default=service_api.DEFAULT_PORT)
    parser.add_argument("--interval", type=float, default=INTERVAL_SECONDS,
                        help="Seconds between two ticks.")
    parser.add_argument("--password", default="", help="The workspace password.")
    parser.add_argument("--save-key", action="store_true",
                        help="Keep the password for the service, locked by the OS.")
    parser.add_argument("--forget-key", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--log", default="", help="The log file (default: settings/service.log).")
    return parser.parse_args(argv)


def _password(args) -> str:
    return (str(args.password or "")
            or os.environ.get("OFFICEMIND_WORKSPACE_PASSWORD", ""))


def _open(path: Path, password: str):
    try:
        return Workspace.open(path, password)
    except WorkspaceError as exc:
        print(f"Cannot open the workspace: {exc}", file=sys.stderr)
        return None
    except Exception as exc:              # noqa: BLE001 - a clear message, not a trace
        print(f"Cannot open the workspace: {exc}", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    args = _parse(list(sys.argv[1:] if argv is None else argv))
    path = Path(args.workspace).expanduser()
    if not path.exists():
        print(f"The workspace folder does not exist: {path}", file=sys.stderr)
        return 2
    if args.status or args.stop:
        # The lock and the token are small files, so no password is needed here.
        class _Folder:
            def folder(self, name):
                target = path / name
                target.mkdir(parents=True, exist_ok=True)
                return target
        client = service_api.running_service(_Folder())
        if client is None:
            print("The service is not running.")
            return 1
        try:
            print(json.dumps(client.status() if args.status else client.stop(), indent=2))
        except service_api.ServiceError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    if args.forget_key:
        opener = _open(path, _password(args))
        if opener is None:
            return 2
        service_key.clear(opener)
        print("The saved service key was removed.")
        return 0
    password = _password(args)
    if args.save_key:
        if not password:
            print("Type the workspace password with --password to save it.", file=sys.stderr)
            return 2
        opener = _open(path, password)
        if opener is None:
            return 2
        try:
            target = service_key.save(opener, password)
        except service_key.KeyStoreError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"The service key is saved at {target}.")
        return 0
    if not password:
        # Read the OS-protected key without opening the workspace first.
        class _Settings:
            def folder(self, name):
                target = path / name
                target.mkdir(parents=True, exist_ok=True)
                return target
        password = service_key.load(_Settings())
    if not password:
        print("No workspace password. Use --save-key once, or --password.", file=sys.stderr)
        return 2
    workspace = _open(path, password)
    if workspace is None:
        return 2
    service = Service(workspace, port=args.port, interval=args.interval,
                      log_path=Path(args.log) if args.log else None)
    if not service.start():
        print(service.error or "The service did not start.", file=sys.stderr)
        return 1
    print(f"OfficeMind Service is running on port {service.port}. Press Ctrl+C to stop.")
    try:
        while not service._stop.is_set():             # noqa: SLF001 - the loop is the program
            service._stop.wait(0.5)                   # noqa: SLF001
    except KeyboardInterrupt:
        pass
    finally:
        service.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
