"""The mailbox listener: start workflows when mail arrives.

The listener reads the project mailbox with the tested code in
``app.agents.channels`` and gives each new message to the dispatcher. A message is
recognised by its ``Message-ID``, so a mailbox read twice never starts the same run
twice.

Filters a trigger can set:

``from_contains``      only mail from this address or text;
``subject_contains``   only mail whose subject holds this text;
``has_attachment``     only mail with a file attached.

``poll()`` reads new mail. ``idle()`` waits on the server with IMAP IDLE when the
server supports it, and returns ``"unsupported"`` when it does not: the service then
keeps polling, which works with every provider.

Plain Python, no Qt.
"""
from __future__ import annotations

import hashlib
import json


def _hash(value) -> str:
    try:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


class MailWatcher:
    """Read the project mailbox and dispatch each new message once."""

    def __init__(self, registry, dispatcher, *, mail=None, fetch=None, limit: int = 20):
        self.registry = registry
        self.dispatcher = dispatcher
        self.mail = mail
        self.fetch = fetch
        self.limit = max(1, int(limit))
        self.last_error = ""

    def poll(self) -> list[dict]:
        """Read new mail and dispatch what matches. Returns the dispatch results."""
        self.last_error = ""
        subs = self.registry.email()
        if not subs:
            return []
        config = self.mail
        if config is None or not getattr(config, "can_receive_email", False):
            self.last_error = ("The mailbox is not set up. Add the mail server on the "
                               "Channels page.")
            return []
        fetch = self.fetch
        if fetch is None:
            from ...agents import channels
            fetch = channels.fetch_mail
        try:
            messages = fetch(config, limit=self.limit, unread_only=True, mark_read=False)
        except Exception as exc:             # noqa: BLE001 - reported, never raised
            self.last_error = f"The mailbox could not be read: {exc}"
            return []
        out = []
        for message in messages or []:
            sender = str(message.get("from") or "")
            subject = str(message.get("subject") or "")
            external = str(message.get("external_id") or "").strip()
            folder = str(message.get("folder") or "")
            event = {"source": "email", "sender": sender, "subject": subject,
                     "folder": folder,
                     "attachments": list(message.get("attachments") or []),
                     "payload": {"mail": [message], "message": message},
                     "key": (f"email:{external}" if external
                             else f"email:{_hash([sender, subject, message.get('date', ''), message.get('text', '')])}")}
            results = self.dispatcher.dispatch(event)
            if results.get("accepted") and results.get("runs"):
                out.append(results)
        return out

    def idle(self, seconds: int = 25) -> str:
        """Wait for the server to say that new mail arrived. Never raises."""
        config = self.mail
        if config is None or not getattr(config, "can_receive_email", False):
            return "unsupported"
        try:
            from ...agents import channels
            return channels.idle_wait(config, seconds=seconds)
        except Exception:                    # noqa: BLE001 - polling is the fallback
            return "unsupported"


__all__ = ["MailWatcher"]
