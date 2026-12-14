"""Turn a raw step error into a short sentence a person can act on.

An integration often answers with a nested JSON body, for example::

    {"response": {"status": 403, "body": {"error": {
        "code": 403, "message": "Request had insufficient authentication scopes.",
        "status": "PERMISSION_DENIED"}}}}

A person should read "Gmail: Permission denied. The connected account is not
allowed to do this." and not the whole body. This module finds the real message,
the status code and a useful hint. The full output stays available, unchanged, in
the step record.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re

# Status codes that mean the same thing on almost every service.
_CODES = {
    400: ("The request was not accepted", "Check the values this step sends."),
    401: ("Sign-in failed", "The account or token is not valid. Reconnect the integration."),
    403: ("Permission denied", "The connected account is not allowed to do this. "
                               "Check the scopes and permissions, or reconnect the integration."),
    404: ("Not found", "Check the address, the record id or the folder name."),
    408: ("The service did not answer in time", "Try again later, or raise the timeout."),
    409: ("The service refused the change", "The record may already exist or be locked."),
    422: ("The service rejected the values", "Check the fields this step sends."),
    429: ("Too many requests", "The service limit is reached. Wait, or send fewer requests."),
}

_AUTH_WORDS = re.compile(r"invalid[_ ]grant|unauthori[sz]ed|authentication|"
                         r"invalid credentials|token expired|access denied|login required",
                         re.I)
_NETWORK_WORDS = re.compile(r"timed? ?out|connection (refused|reset|aborted)|"
                            r"name or service not known|getaddrinfo|unreachable|"
                            r"network is unreachable|ssl", re.I)


def _as_data(value):
    """A dict or list from ``value``; JSON text is parsed, other text stays text."""
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text[0] not in "{[":
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _walk(data, found: dict, depth: int = 0) -> None:
    """Collect the first message, the code and the reason from nested data."""
    if depth > 6:
        return
    if isinstance(data, dict):
        for key, value in data.items():
            low = str(key).lower()
            if low in ("message", "error_description", "errormessage", "detail") \
                    and isinstance(value, (str, int, float)) and str(value).strip():
                found.setdefault("message", str(value).strip())
            elif low == "reason" and isinstance(value, str) and value.strip():
                found.setdefault("reason", value.strip())
            elif low in ("code", "status", "statuscode", "http_status") \
                    and isinstance(value, (int, float)):
                found.setdefault("code", int(value))
            elif low == "error" and isinstance(value, str) and value.strip():
                found.setdefault("message", value.strip())
            _walk(value, found, depth + 1)
    elif isinstance(data, list):
        for item in data:
            _walk(item, found, depth + 1)


def _plain_text(value) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def explain(value, *, status: str = "") -> dict:
    """``{title, message, hint, code}`` for one step error or output.

    ``value`` is the error text, the node output, or a whole step. An empty result
    means the step has no error.
    """
    if isinstance(value, dict) and ("status" in value or "output" in value):
        step = value
        value = (step.get("error") or step.get("Note") or step.get("note")
                 or (step.get("output") if step.get("status") == "error" else ""))
        status = status or str(step.get("status") or "")
    data = _as_data(value)
    found: dict = {}
    if data is not None:
        _walk(data, found)
    text = _plain_text(value)
    if data is None and text:
        found.setdefault("message", text)

    code = found.get("code") or 0
    reason = str(found.get("reason") or "").strip()
    message = str(found.get("message") or "").strip()
    if not message:
        message = reason or (text[:300] if text else "")

    if status == "error" and not message:
        message = "This step stopped the run."

    title, hint = _title_for(code, reason, message)
    if not title:
        return {"title": "", "message": "", "hint": "", "code": str(code or "")}
    if reason and reason.lower() not in message.lower():
        message = f"{message} ({reason})" if message else reason
    return {"title": title, "message": message, "hint": hint,
            "code": str(code) if code else ""}


def _title_for(code: int, reason: str, message: str) -> tuple[str, str]:
    words = f"{reason} {message}"
    if code in _CODES:
        return _CODES[code]
    if code and code >= 500:
        return ("The service had a problem",
                "This is on the service side. Try again later.")
    if _AUTH_WORDS.search(words):
        return ("Sign-in failed",
                "The account or token is not valid. Reconnect the integration.")
    if _NETWORK_WORDS.search(words):
        return ("The service could not be reached",
                "Check the internet connection, the address and the firewall.")
    if message or reason:
        return ("The step failed", "Read the message, then fix the step settings.")
    return ("", "")


def sentence(error: dict) -> str:
    """One line for a list: ``Permission denied — Request had insufficient scopes.``"""
    if not error or not error.get("title"):
        return ""
    message = error.get("message") or ""
    if message and message != error["title"]:
        return f"{error['title']} — {message}"
    return error["title"]
