"""Answer links: the Approve and Reject buttons in the approval email.

The buttons open a small web page that this app serves while it is open. The page
writes the decision to the shared approvals table at once, so the person does not
reply to the email. The app then reads the table, finds the approved request and
sends the next step, for example the email to the director.

The link carries a signed token, so a stranger cannot approve a request. The secret
that signs the token is kept in the project (``settings/approval_links.json``).

The address in the email is the **Answer link** of the approval node. It must reach
the computer that runs the app: ``http://127.0.0.1:8765`` on this computer, or the
computer's network address such as ``http://192.168.1.20:8765`` from a phone on the
same network.

Plain Python, no Qt.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_ANSWER_URL = "http://127.0.0.1:8765"
KEY_FILE = "settings/approval_links.json"
DECISIONS = ("approve", "reject")


# --------------------------------------------------------------- the link
def _key(workspace) -> str:
    """The secret that signs an answer link, made once and kept in the project."""
    if workspace is None:
        return ""
    try:
        saved = workspace.read_json(KEY_FILE, {}) or {}
        key = str(saved.get("key") or "") if isinstance(saved, dict) else ""
    except Exception:                     # a damaged file must not stop approvals
        return ""
    if key:
        return key
    key = secrets.token_hex(24)
    try:
        workspace.write_json(KEY_FILE, {"key": key})
    except Exception:
        return ""
    return key


def token(workspace, approval_id: str, decision: str, email: str = "") -> str:
    """The signed part of a link, so a made-up link cannot answer a request."""
    key = _key(workspace)
    if not key:
        return ""
    text = f"{approval_id}|{decision}|{email}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), text, hashlib.sha256).hexdigest()[:40]


def answer_url(config: dict) -> str:
    """The address the email buttons open, from the approval node."""
    return str((config or {}).get("answer_url") or DEFAULT_ANSWER_URL).strip().rstrip("/")


def link(workspace, base: str, approval_id: str, decision: str, email: str = "") -> str:
    """The full address of one button, or '' when it cannot be signed."""
    sign = token(workspace, approval_id, decision, email)
    if not sign:
        return ""
    query = urllib.parse.urlencode({"id": approval_id, "t": sign, "e": email})
    return f"{str(base or DEFAULT_ANSWER_URL).rstrip('/')}/{decision}?{query}"


def buttons(workspace, base: str, approval_id: str, email: str = "") -> list[tuple[str, str]]:
    """The (label, address) pair of the two buttons."""
    out = []
    for decision, label in (("approve", "Approve"), ("reject", "Reject")):
        address = link(workspace, base, approval_id, decision, email)
        if address:
            out.append((label, address))
    return out


# -------------------------------------------------------------- the answer
def check_link(workspace, path: str, query: dict) -> dict:
    """Read one answer link. No decision is made here, so a mail scanner is harmless."""
    decision = str(path or "").strip("/").lower()
    if decision not in DECISIONS:
        return {"code": 404, "ok": False, "title": "Page not found",
                "message": "Use the Approve or Reject button in the approval email."}
    approval_id = str((query.get("id") or [""])[0]).strip()
    sign = str((query.get("t") or [""])[0]).strip()
    email = str((query.get("e") or [""])[0]).strip()
    wanted = token(workspace, approval_id, decision, email)
    if not approval_id or not wanted or not hmac.compare_digest(sign, wanted):
        return {"code": 403, "ok": False, "title": "This link is not valid",
                "message": "Ask the workflow owner for a new approval email.",
                "saved": False}
    from .approvals import PENDING, ApprovalStore

    record = ApprovalStore(workspace).store.get(approval_id)
    if record is None:
        return {"code": 404, "ok": False, "title": "Approval not found",
                "message": "This approval request is not in this project.",
                "saved": False}
    if record.get("status") != PENDING:
        return {"code": 200, "ok": False, "title": "Already answered",
                "message": f"This request is {record.get('status')} already.",
                "saved": False}
    title = str(record.get("title") or approval_id)
    message = str(record.get("message") or "").strip()
    return {"code": 200, "ok": True, "decision": decision, "id": approval_id,
            "email": email, "title": "Confirm your answer",
            "message": (f"{title}\n\n{message}" if message else title)
                       + f"\n\nYour answer will be {decision}.",
            "saved": False}


def answer_click(workspace, path: str, query: dict) -> tuple[int, dict]:
    """Answer one press of the confirm button: write the decision. ``(code, page data)``."""
    found = check_link(workspace, path, query)
    if not found.get("ok"):
        return found.get("code", 400), found
    from .approvals import ApprovalStore

    decision, approval_id, email = found["decision"], found["id"], found["email"]
    store = ApprovalStore(workspace)
    try:
        store.decide(approval_id, "", decision == "approve",
                     comment="Answered with the button in the email",
                     employee_email=email)
    except (KeyError, ValueError) as exc:
        return 409, {"title": "The answer was not saved", "message": str(exc),
                     "saved": False}
    written = store.table_note()
    message = f"The request is {decision}d. The decision is saved."
    if written:
        message += " " + written
    message += " The workflow goes on now and sends the next step."
    return 200, {"title": "Thank you", "message": message, "saved": True}


def _confirm_form(action: str, decision: str) -> str:
    """The one button that makes the answer real. Only a POST decides."""
    label = "Yes, approve" if decision == "approve" else "Yes, reject"
    colour = "#1a7f4b" if decision == "approve" else "#b3382f"
    return (
        f"<form method='post' action='{html.escape(action, quote=True)}' style='margin-top:18px'>"
        "<input type='hidden' name='confirm' value='yes'>"
        f"<button type='submit' style='background:{colour};color:#ffffff;border:0;"
        "border-radius:8px;padding:12px 22px;font-size:15px'>"
        f"{label}</button></form>")


def _page(data: dict) -> bytes:
    title = html.escape(str(data.get("title") or "OfficeMind"))
    message = html.escape(str(data.get("message") or ""))
    form = str(data.get("form") or "")
    body = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{title}</title></head>"
        "<body style=\"font-family:Arial,sans-serif;background:#f5f6f8;margin:0;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh\">"
        "<div style=\"background:#ffffff;border-radius:12px;padding:28px 32px;"
        "max-width:440px;box-shadow:0 8px 24px rgba(0,0,0,.08)\">"
        f"<h2 style='margin:0 0 10px;color:#1f2430'>{title}</h2>"
        f"<p style='margin:0;color:#3d4351;line-height:1.5;white-space:pre-wrap'>{message}</p>"
        f"{form}"
        "<p style='margin:18px 0 0;color:#8a8f9c;font-size:12px'>OfficeMind</p>"
        "</div></body></html>")
    return body.encode("utf-8")


class AnswerServer:
    """The small web server that answers the email buttons while the app is open."""

    def __init__(self, workspace, base_url: str = DEFAULT_ANSWER_URL, on_answer=None):
        self.workspace = workspace
        self.base_url = str(base_url or DEFAULT_ANSWER_URL).strip().rstrip("/")
        self.on_answer = on_answer
        self.error = ""
        self._server = None
        self._thread = None

    def port(self) -> int:
        parts = urllib.parse.urlsplit(self.base_url)
        if parts.port:
            return int(parts.port)
        return 443 if parts.scheme == "https" else 80

    def start(self) -> bool:
        """Listen on the port of the address. Returns True when it is ready."""
        if self._server is not None:
            return True
        try:
            self._server = ThreadingHTTPServer(("0.0.0.0", self.port()), self._handler())
        except OSError as exc:
            self.error = f"The approval buttons cannot use port {self.port()}: {exc}"
            self._server = None
            return False
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    def _handler(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, data: dict) -> None:
                body = _page(data)
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                if data.get("saved") and owner.on_answer is not None:
                    try:
                        owner.on_answer()
                    except Exception:          # noqa: BLE001 - the page still shows
                        pass

            def do_GET(self):                      # noqa: N802 - the name is fixed
                # A link scanner opens this page. Show the request; do not answer it.
                parsed = urllib.parse.urlsplit(self.path)
                found = check_link(owner.workspace, parsed.path,
                                   urllib.parse.parse_qs(parsed.query))
                if found.get("ok"):
                    found = {**found, "form": _confirm_form(self.path, found["decision"])}
                self._send(found.get("code", 200), found)

            def do_POST(self):                     # noqa: N802 - the name is fixed
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
                form = urllib.parse.parse_qs(raw)
                if (form.get("confirm") or [""])[0] != "yes":
                    self._send(400, {"title": "Please press the button",
                                     "message": "Open the link again and press the button "
                                                "to record your answer.",
                                     "saved": False})
                    return
                parsed = urllib.parse.urlsplit(self.path)
                code, data = answer_click(owner.workspace, parsed.path,
                                          urllib.parse.parse_qs(parsed.query))
                self._send(code, data)

            def log_message(self, *_args):
                pass                            # no console noise for every click

        return Handler


def answer_for_workspace(workspace) -> str:
    """The answer address the first workflow approval node asks for, or ''."""
    if workspace is None:
        return ""
    stems = workspace.flow_stems() if hasattr(workspace, "flow_stems") else []
    for stem in stems:
        try:
            flow = workspace.load_flow(stem)
        except Exception:                       # one damaged workflow must not hide the rest
            continue
        for node in flow.get("nodes") or []:
            if str(node.get("type") or "") == "approval":
                return answer_url(node.get("config") or {})
    return ""


__all__ = ["DEFAULT_ANSWER_URL", "AnswerServer", "answer_click", "answer_for_workspace",
           "answer_url", "buttons", "check_link", "link", "token"]
