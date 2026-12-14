"""The local API of the OfficeMind Service, and the client the window uses.

The service listens on 127.0.0.1 only. Every call needs the token in
``settings/service_token``. The service writes one lock file, so two services
cannot run on one workspace.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_FILE = "settings/service_token"
LOCK_FILE = "settings/service.lock"
DEFAULT_PORT = 8790


class ServiceError(RuntimeError):
    """The service did not answer. The message is safe to show a person."""


# ------------------------------------------------------------------ files
def _file(workspace, relative: str) -> Path:
    folder = Path(workspace.folder("settings")) if workspace is not None else Path("settings")
    return folder / relative.rsplit("/", 1)[-1]


def read_token(workspace) -> str:
    if workspace is None:
        return ""
    try:
        target = _file(workspace, TOKEN_FILE)
        return target.read_text(encoding="utf-8").strip() if target.exists() else ""
    except OSError:
        return ""


def ensure_token(workspace) -> str:
    """Make the token once, so the window and the service share it."""
    token = read_token(workspace)
    if token:
        return token
    token = secrets.token_hex(32)
    target = _file(workspace, TOKEN_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(token, encoding="utf-8")
    try:
        target.chmod(0o600)
    except OSError:                     # Windows ignores this; the file is per user
        pass
    return token


def read_lock(workspace) -> dict:
    if workspace is None:
        return {}
    try:
        target = _file(workspace, LOCK_FILE)
        data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_lock(workspace, port: int, pid: int | None = None) -> None:
    target = _file(workspace, LOCK_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"pid": int(pid or os.getpid()), "port": int(port)}),
                      encoding="utf-8")


def clear_lock(workspace) -> None:
    try:
        _file(workspace, LOCK_FILE).unlink()
    except FileNotFoundError:
        pass


def is_pid_alive(pid: int) -> bool:
    if int(pid or 0) <= 0:
        return False
    if os.name == "nt":
        import ctypes                    # noqa: PLC0415 - Windows only

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) \
                and code.value == 259                 # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ the client
class ServiceClient:
    """Talks to the service: status, approvals, decide, run, tick, stop."""

    def __init__(self, workspace=None, *, host: str = "127.0.0.1", port: int = 0,
                 token: str = ""):
        self.workspace = workspace
        self.host = host or "127.0.0.1"
        self.port = int(port or 0)
        self.token = token or (read_token(workspace) if workspace is not None else "")

    def _call(self, method: str, path: str, body: dict | None = None,
              timeout: float = 10.0) -> dict:
        url = f"http://{self.host}:{self.port}/api/{path}"
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310
                return json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read(300).decode("utf-8", errors="replace")
            try:
                message = json.loads(detail).get("error") or detail
            except ValueError:
                message = detail
            raise ServiceError(message or f"The service said {exc.code}.") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ServiceError(f"The service is not reachable on port {self.port}: {exc}") from exc

    def status(self) -> dict:
        return self._call("GET", "status", timeout=2.5)

    def approvals(self) -> list[dict]:
        return list(self._call("GET", "approvals").get("approvals") or [])

    def decide(self, record_id: str, approved: bool, comment: str = "") -> dict:
        return self._call("POST", "approvals/decide",
                          {"id": record_id, "approve": bool(approved), "comment": comment})

    def run(self, flow_id: str) -> dict:
        return self._call("POST", "runs", {"flow_id": flow_id})

    def cancel(self, run_id: str) -> dict:
        return self._call("POST", "runs/cancel", {"run_id": run_id})

    def tick(self) -> dict:
        return self._call("POST", "tick", {})

    def sync(self) -> dict:
        return self._call("POST", "sync", {})

    def reload(self) -> dict:
        return self._call("POST", "reload", {})

    def stop(self) -> dict:
        return self._call("POST", "shutdown", {})


def running_service(workspace, timeout: float = 1.5) -> ServiceClient | None:
    """The service of this workspace, or None when it is not running."""
    lock = read_lock(workspace)
    if not lock or not is_pid_alive(int(lock.get("pid") or 0)):
        return None
    token = read_token(workspace)
    if not token:
        return None
    client = ServiceClient(workspace, port=int(lock.get("port") or DEFAULT_PORT), token=token)
    try:
        client._call("GET", "status", timeout=timeout)   # noqa: SLF001 - one ping
    except ServiceError:
        return None
    return client


__all__ = ["DEFAULT_PORT", "LOCK_FILE", "ServiceClient", "ServiceError", "TOKEN_FILE",
           "clear_lock", "ensure_token", "is_pid_alive", "read_lock", "read_token",
           "running_service", "write_lock"]
