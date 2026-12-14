"""Google sign-in, so a Google Sheet needs no copied token.

The person clicks "Sign in with Google". A browser opens Google's own consent
page, the answer comes back to this computer on 127.0.0.1, and the app keeps the
access token and the refresh token in the integration's settings. Later tests
ask Google for a fresh access token on their own.

Plain Python, no Qt, so the whole flow can be tested headless:

* :func:`consent_url` builds the address (with PKCE and a state value);
* :class:`GoogleSignIn` runs the local listener, opens the browser and exchanges
  the code;
* :func:`access_token` returns a usable access token from saved settings.

The saved fields are ``token``, ``refresh_token``, ``client_id`` and
``client_secret``. A desktop client ID and secret come from Google Cloud Console
(OAuth client type: Desktop app).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
DEFAULT_SCOPES = (SHEETS_SCOPE,)
TIMEOUT = 30
WAIT_SECONDS = 180


class GoogleSignInError(Exception):
    """Sign-in or token exchange failed. The message is safe to show a person."""


# ------------------------------------------------------------------- requests
def _error_text(raw: bytes) -> str:
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return ""
    if isinstance(data, dict):
        return str(data.get("error_description") or data.get("error") or "")
    return ""


def _token_request(url: str, fields: dict) -> dict:
    """POST a form to Google's token endpoint and return the JSON answer."""
    data = urlencode({k: str(v) for k, v in fields.items()}).encode("utf-8")
    request = Request(url, data=data, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "User-Agent": "OfficeMind",
    })
    try:
        with urlopen(request, timeout=TIMEOUT) as answer:      # noqa: S310 - fixed https address
            raw = answer.read(64 * 1024)
    except HTTPError as exc:
        raw = exc.read(64 * 1024) if exc.fp else b""
        raise GoogleSignInError(_error_text(raw) or f"Google answered HTTP {exc.code}.") from exc
    except (URLError, OSError) as exc:
        raise GoogleSignInError(f"Google was not reached: {exc}") from exc
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except ValueError as exc:
        raise GoogleSignInError("Google's answer was not readable.") from exc
    if not isinstance(payload, dict):
        raise GoogleSignInError("Google's answer was not readable.")
    return payload


# --------------------------------------------------------------------- PKCE
def parse_scopes(text) -> tuple:
    """Scopes typed by a person: one per line, space or comma."""
    return tuple(part for part in re.split(r"[\s,]+", str(text or "").strip()) if part)


def pkce_pair() -> tuple[str, str]:
    """A random verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def consent_url(client_id: str, redirect_uri: str, scopes=DEFAULT_SCOPES, state: str = "",
                challenge: str = "", login_hint: str = "") -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    if challenge:
        params["code_challenge"] = challenge
        params["code_challenge_method"] = "S256"
    if login_hint:
        params["login_hint"] = login_hint
    return AUTH_URL + "?" + urlencode(params)


def exchange_code(client_id: str, code: str, redirect_uri: str, verifier: str,
                  client_secret: str = "", requester=None) -> dict:
    """Trade the browser's code for tokens."""
    if not client_id or not code:
        raise GoogleSignInError("The sign-in answer had no code.")
    fields = {"code": code, "client_id": client_id, "redirect_uri": redirect_uri,
              "grant_type": "authorization_code"}
    if client_secret:
        fields["client_secret"] = client_secret
    if verifier:
        fields["code_verifier"] = verifier
    payload = (requester or _token_request)(TOKEN_URL, fields)
    token = str(payload.get("access_token") or "")
    if not token:
        raise GoogleSignInError(_error_text(json.dumps(payload).encode("utf-8"))
                                or "Google sent no access token.")
    return {
        "access_token": token,
        "refresh_token": str(payload.get("refresh_token") or ""),
        "scope": str(payload.get("scope") or " ".join(DEFAULT_SCOPES)),
        "expires_in": int(payload.get("expires_in") or 0),
        "expires_at": _expiry(payload.get("expires_in")),
    }


def refresh_access_token(client_id: str, client_secret: str, refresh_token: str,
                         requester=None) -> dict:
    """Ask Google for a new access token from a saved refresh token."""
    if not client_id or not refresh_token:
        raise GoogleSignInError("Sign in with Google again: there is no refresh token.")
    fields = {"client_id": client_id, "refresh_token": refresh_token,
              "grant_type": "refresh_token"}
    if client_secret:
        fields["client_secret"] = client_secret
    payload = (requester or _token_request)(TOKEN_URL, fields)
    token = str(payload.get("access_token") or "")
    if not token:
        raise GoogleSignInError(_error_text(json.dumps(payload).encode("utf-8"))
                                or "Google sent no access token.")
    return {"access_token": token, "expires_in": int(payload.get("expires_in") or 0),
            "expires_at": _expiry(payload.get("expires_in"))}


def access_token(config: dict, requester=None) -> str:
    """A usable access token from saved settings, refreshed when possible."""
    token = str(config.get("token") or "").strip()
    refresh = str(config.get("refresh_token") or "").strip()
    client_id = str(config.get("client_id") or "").strip()
    if refresh and client_id:
        try:
            return refresh_access_token(client_id, str(config.get("client_secret") or ""),
                                        refresh, requester=requester)["access_token"]
        except GoogleSignInError:
            if token:
                return token
            raise
    if token:
        return token
    raise GoogleSignInError("Sign in with Google first, then test the connection again.")


_REFUSAL_HINTS = {
    "access_denied": "Sign in with the Google account that owns the Google Cloud project, "
                     "or add that account as a test user on the OAuth consent screen. "
                     "If the app is still in Testing, only test users can sign in.",
    "admin_policy_enforced": "Your Google Workspace administrator blocks this app. "
                             "Ask the administrator to allow it.",
    "invalid_client": "The client ID or secret is wrong, or the client is not type "
                      "Desktop app. Check the values from Google Cloud Console.",
    "redirect_uri_mismatch": "The client is not type Desktop app. Change the client type, "
                             "then sign in again.",
    "invalid_scope": "The Sheets permission is not allowed for this client. "
                     "Add it on the OAuth consent screen.",
    "unsupported_response_type": "The client is not type Desktop app. Change the client type.",
}


def _refusal(code: str) -> str:
    """A message a person can act on, with the code Google sent."""
    hint = _REFUSAL_HINTS.get(code, "Check the client ID, the client type and the "
                                    "permissions in Google Cloud Console.")
    return f"Google refused the sign-in ({code}). {hint}"


def _expiry(expires_in) -> str:
    try:
        seconds = int(expires_in or 0)
    except (TypeError, ValueError):
        seconds = 0
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


# ------------------------------------------------------------ local listener
_PAGE = (b"<!doctype html><html><head><meta charset=\"utf-8\"><title>OfficeMind</title>"
         b"</head><body style=\"font-family:sans-serif;padding:48px;text-align:center\">"
         b"<h2>Sign-in finished</h2><p>You can close this tab and go back to OfficeMind.</p>"
         b"</body></html>")


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:                        # noqa: N802 - Qt-free stdlib name
        query = parse_qs(urlparse(self.path).query)
        code = (query.get("code") or [""])[0]
        error = (query.get("error") or [""])[0]
        state = (query.get("state") or [""])[0]
        if (code or error) and self.server.answer is None:
            self.server.answer = {"code": code, "error": error, "state": state}
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(_PAGE)))
        self.end_headers()
        self.wfile.write(_PAGE)

    def log_message(self, *args) -> None:            # keep the console quiet
        return


class _Server(HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address):
        super().__init__(address, _Handler)
        self.answer: dict | None = None


class GoogleSignIn:
    """One sign-in: a local listener, a consent address and the token exchange."""

    def __init__(self, client_id: str, client_secret: str = "", scopes=DEFAULT_SCOPES,
                 opener=None, requester=None, host: str = "127.0.0.1",
                 wait: float = WAIT_SECONDS):
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.scopes = tuple(scopes or DEFAULT_SCOPES)
        self.opener = opener
        self.requester = requester
        self.host = host
        self.wait_seconds = wait
        self.server: _Server | None = None
        self.thread: threading.Thread | None = None
        self.redirect_uri = ""
        self.state = secrets.token_urlsafe(16)
        self.verifier, self.challenge = pkce_pair()
        self.url = ""
        self._cancelled = False

    # lifecycle
    def start(self) -> str:
        """Start the local listener and return the consent address."""
        if not self.client_id:
            raise GoogleSignInError("Add your Google client ID first.")
        self.server = _Server((self.host, 0))
        self.redirect_uri = f"http://{self.host}:{self.server.server_port}/"
        self.url = consent_url(self.client_id, self.redirect_uri, self.scopes,
                               self.state, self.challenge)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()
        return self.url

    def _serve(self) -> None:
        try:
            self.server.serve_forever(poll_interval=0.2)
        except OSError:                              # the socket was closed on purpose
            return

    def open(self) -> None:
        (self.opener or webbrowser.open)(self.url)

    def answer(self, timeout: float | None = None) -> dict | None:
        """Wait for the browser's answer. ``None`` when the sign-in was cancelled."""
        deadline = time.monotonic() + (self.wait_seconds if timeout is None else timeout)
        while time.monotonic() < deadline:
            if self.server is not None and self.server.answer:
                return self.server.answer
            if self._cancelled:
                return None
            time.sleep(0.05)
        raise GoogleSignInError("No answer came from the browser. Try the sign-in again.")

    def exchange(self, answer: dict) -> dict:
        if not answer:
            raise GoogleSignInError("The sign-in was cancelled.")
        if answer.get("error"):
            raise GoogleSignInError(_refusal(str(answer["error"])))
        if answer.get("state") and answer["state"] != self.state:
            raise GoogleSignInError("The answer did not belong to this sign-in. Try again.")
        return exchange_code(self.client_id, answer.get("code", ""), self.redirect_uri,
                             self.verifier, self.client_secret, requester=self.requester)

    def run(self) -> dict:
        """Start, open the browser, wait for the answer and get the tokens."""
        self.start()
        try:
            self.open()
            return self.exchange(self.answer())
        finally:
            self.close()

    def cancel(self) -> None:
        self._cancelled = True

    def close(self) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
            except (OSError, RuntimeError):
                pass
            try:
                self.server.server_close()
            except OSError:
                pass
            self.server = None


def sign_in(client_id: str, client_secret: str = "", scopes=DEFAULT_SCOPES,
            opener=None, requester=None, wait: float = WAIT_SECONDS) -> dict:
    """Run one sign-in from start to finish. Returns the tokens."""
    return GoogleSignIn(client_id, client_secret, scopes, opener=opener,
                        requester=requester, wait=wait).run()


__all__ = [
    "AUTH_URL", "TOKEN_URL", "SHEETS_SCOPE", "DEFAULT_SCOPES", "GoogleSignIn",
    "GoogleSignInError", "access_token", "consent_url", "exchange_code",
    "parse_scopes", "pkce_pair", "refresh_access_token", "sign_in",
]
