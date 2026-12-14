"""Online approvals through the hosted project in ``web/`` (Next.js on Vercel).

Used when the approval node's Answer link starts with https://. The API key comes
from OFFICEMIND_API_KEY or ``settings/approval_online.json`` ({"api_key": "..."}).
Plain Python, no Qt.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

SETTING = "settings/approval_online.json"


def is_online(base: str, workspace=None) -> bool:
    """True for the hosted web API, which is always an https:// address."""
    return str(base or "").strip().lower().startswith("https://")


def base_url(workspace) -> str:
    """The saved address of the online project, or an empty text."""
    if workspace is None:
        return ""
    try:
        saved = workspace.read_json(SETTING, {}) or {}
    except Exception:                     # a damaged file means no saved address
        return ""
    return str(saved.get("url") or "").strip().rstrip("/")


def api_key(workspace) -> str:
    key = os.environ.get("OFFICEMIND_API_KEY", "")
    if key or workspace is None:
        return key
    try:
        saved = workspace.read_json(SETTING, {}) or {}
    except Exception:
        return ""
    return str(saved.get("api_key") or "")


def request(workspace, base: str, method: str, path: str,
            body: dict | None = None, query: str = "") -> dict:
    """One call to the approvals web API. ``path`` is below ``/api``."""
    key = api_key(workspace)
    if not key:
        raise RuntimeError("The online approval API key is not set.")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(
        f"{base.rstrip('/')}/api/{path}{query}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:   # noqa: S310
            return json.loads(answer.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", errors="replace")
        raise RuntimeError(f"The approvals service said {exc.code}: {detail}") from exc


def _call(workspace, base: str, method: str, body: dict | None = None, query: str = "",
          path: str = "approvals") -> dict:
    return request(workspace, base, method, path, body=body, query=query)


def health(workspace, base: str) -> None:
    _call(workspace, base, "GET", path="health")


def register(workspace, base: str, record: dict, emails: list[str]) -> dict:
    """``{email: private page address}`` for each approver."""
    return _call(workspace, base, "POST", {
        "id": record["id"], "title": record.get("title", ""),
        "message": record.get("message", ""), "due": record.get("due", ""),
        "table": str((record.get("online_table") or "")),
        "mode": str(record.get("mode") or ""), "emails": emails})["links"]


def close(workspace, record: dict) -> None:
    """Best effort: stop the links of a finished request."""
    try:
        _call(workspace, record["online"], "PATCH",
              {"id": record["id"], "status": record["status"]})
    except Exception:                     # noqa: BLE001 - never stops an approval
        pass


def pull(approvals) -> list[dict]:
    """Apply the answers given on the web page to the waiting requests."""
    waiting: dict[str, list[str]] = {}
    for record in approvals.pending():
        if record.get("online"):
            waiting.setdefault(record["online"], []).append(record["id"])
    changed = []
    for base, ids in waiting.items():
        query = "?" + urllib.parse.urlencode({"ids": ",".join(ids)})
        for vote in _call(approvals.workspace, base, "GET", query=query)["votes"]:
            record = approvals.store.get(vote["id"])
            email = vote["email"].strip().lower()
            if (not record or record["status"] != "pending"
                    or email in record.get("online_votes", [])):
                continue
            listed = any(str(s.get("email") or "").strip().lower() == email
                         for s in record["steps"])
            if not listed:                # a vote from someone who is not an approver
                continue
            try:
                record = approvals.decide(
                    vote["id"], "-", vote["decision"] == "approve",
                    comment=vote.get("comment", ""), employee_email=email)
            except (KeyError, ValueError):
                continue            # for example, not this approver's turn yet
            record.setdefault("online_votes", []).append(email)
            changed.append(approvals.save(record))
    return changed


__all__ = ["SETTING", "api_key", "base_url", "close", "health", "is_online", "pull",
           "register", "request"]
