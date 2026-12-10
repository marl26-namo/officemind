"""Email and WhatsApp: parsing inbound messages, verifying senders, delivering the outbox.

Network calls go through small injectable callables so everything is testable
without a mail server or a WhatsApp account.
"""
from __future__ import annotations

import hashlib
import hmac
import imaplib
import json
import mimetypes
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Callable

from .engine import Inbound
from .store import OrgStore, normalize_email

GRAPH_URL = "https://graph.facebook.com/v20.0"
MAX_ATTEMPTS = 3
SECRET_NAMES = {"smtp_password": "OFFICEMIND_SMTP_PASSWORD", "imap_password": "OFFICEMIND_IMAP_PASSWORD",
                "whatsapp_token": "OFFICEMIND_WHATSAPP_TOKEN",
                "whatsapp_app_secret": "OFFICEMIND_WHATSAPP_APP_SECRET",
                "whatsapp_verify_token": "OFFICEMIND_WHATSAPP_VERIFY_TOKEN"}


class DeliveryError(RuntimeError):
    pass


# ----------------------------------------------------- custom messaging channels
_MESSAGING: dict[str, dict] = {}


def register_messaging(records) -> None:
    """Keep the custom 'Messaging channel' integrations (WhatsApp, SMS, Telegram ... any API)."""
    _MESSAGING.clear()
    for record in records or []:
        if isinstance(record, dict) and record.get("type") == "Messaging channel":
            _MESSAGING[record["id"]] = record


def messaging_choices() -> list[tuple[str, str]]:
    return [(r["name"], rid) for rid, r in _MESSAGING.items()]


def send_via_integration(integration_id: str, address: str, body: str,
                         opener=urllib.request.urlopen) -> None:
    """Send one message through a custom messaging integration.

    The integration's body template may use {{to}} and {{message}}; with no template a
    plain JSON object {"to": ..., "message": ...} is sent.
    """
    record = _MESSAGING.get(integration_id)
    if record is None:
        raise DeliveryError("The messaging integration no longer exists.")
    cfg = record.get("config", {})
    url = (cfg.get("url") or "").strip()
    if not url:
        raise DeliveryError(f"{record['name']} has no send address.")
    template = (cfg.get("body") or "").strip() or '{"to": "{{to}}", "message": "{{message}}"}'
    payload = template.replace("{{to}}", json.dumps(address)[1:-1]) \
                      .replace("{{message}}", json.dumps(body)[1:-1])
    headers = {"Content-Type": "application/json"}
    try:
        extra = json.loads(cfg.get("headers") or "{}")
        headers.update({str(k): str(v) for k, v in extra.items()})
    except (ValueError, AttributeError):
        pass
    auth = cfg.get("auth", "None")
    if auth == "Bearer token":
        headers["Authorization"] = f"Bearer {cfg.get('token', '')}"
    elif auth == "API key":
        headers[cfg.get("header_name") or "X-API-Key"] = cfg.get("api_key", "")
    elif auth == "Basic":
        import base64
        raw = f"{cfg.get('username', '')}:{cfg.get('password', '')}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    request = urllib.request.Request(url, data=payload.encode("utf-8"), headers=headers,
                                     method=cfg.get("method") or "POST")
    try:
        with opener(request, timeout=30) as response:
            response.read(1024)
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", errors="replace")
        raise DeliveryError(f"{record['name']} HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise DeliveryError(f"{record['name']}: {exc}") from exc


@dataclass
class ChannelConfig:
    """Non-secret settings live in the store; secrets come from env / Credential Manager."""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"      # ssl | starttls | none
    smtp_user: str = ""
    mail_from: str = ""
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_folder: str = "INBOX"
    require_mail_auth: bool = True        # reject mail without SPF/DKIM pass
    whatsapp_phone_id: str = ""
    messaging_integration_id: str = ""    # custom "Messaging channel" integration used for sending
    webhook_host: str = "127.0.0.1"
    webhook_port: int = 8765
    secrets: dict[str, str] = field(default_factory=dict)

    KEYS = ("smtp_host", "smtp_port", "smtp_security", "smtp_user", "mail_from", "imap_host",
            "imap_port", "imap_user", "imap_folder", "require_mail_auth", "whatsapp_phone_id", "messaging_integration_id",
            "webhook_host", "webhook_port")

    @classmethod
    def load(cls, store: OrgStore, secret_getter: Callable[[str], str | None] | None = None) -> "ChannelConfig":
        cfg = cls()
        for key in cls.KEYS:
            raw = store.get_setting(f"channel.{key}", "")
            if raw == "":
                continue
            default = getattr(cfg, key)
            setattr(cfg, key, (raw == "1") if isinstance(default, bool)
                    else int(raw) if isinstance(default, int) else raw)
        getter = secret_getter or _default_secret_getter
        cfg.secrets = {k: (getter(env) or "") for k, env in SECRET_NAMES.items()}
        return cfg

    def save(self, store: OrgStore) -> None:
        for key in self.KEYS:
            value = getattr(self, key)
            store.set_setting(f"channel.{key}", ("1" if value else "0") if isinstance(value, bool) else str(value))

    @property
    def can_send_email(self) -> bool:
        return bool(self.smtp_host and (self.mail_from or self.smtp_user))

    @property
    def can_receive_email(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.secrets.get("imap_password"))

    @property
    def can_use_whatsapp(self) -> bool:
        return bool(self.whatsapp_phone_id and self.secrets.get("whatsapp_token"))

    @property
    def can_use_custom_messaging(self) -> bool:
        return bool(self.messaging_integration_id and self.messaging_integration_id in _MESSAGING)

    @property
    def can_message(self) -> bool:
        return self.can_use_custom_messaging or self.can_use_whatsapp


def _default_secret_getter(name: str) -> str | None:
    try:
        from ..services.credentials import get_provider_key
        return get_provider_key(name)
    except Exception:
        return None


# ===================================================================== inbound email
_QUOTE_START = re.compile(r"^(on .{5,120} wrote:|-{2,}\s*original message\s*-{2,}|from:\s.+|_{5,})\s*$", re.I)


def split_quoted(text: str) -> tuple[str, str]:
    """Separate what the sender typed from the quoted/forwarded text beneath it."""
    top, quoted, in_quote = [], [], False
    for line in text.splitlines():
        if not in_quote and (_QUOTE_START.match(line.strip()) or line.lstrip().startswith(">")):
            in_quote = True
        if in_quote:
            quoted.append(line.lstrip("> ").rstrip() if line.lstrip().startswith(">") else line.rstrip())
        else:
            top.append(line.rstrip())
    body = "\n".join(top).strip()
    body = re.split(r"\n--\s*\n", body)[0].strip()   # drop "-- " signatures
    return body, "\n".join(quoted).strip()


class SenderRejected(ValueError):
    pass


def parse_inbound_email(raw: bytes, require_auth: bool = True) -> Inbound:
    """Parse an RFC 822 message into an Inbound. Raises SenderRejected if it looks spoofed.

    The From header alone is trivially forged, so by default the receiving server
    must have stamped an Authentication-Results header with spf=pass or dkim=pass.
    """
    msg = message_from_bytes(raw, policy=policy.default)
    address = normalize_email(parseaddr(str(msg.get("From", "")))[1])
    if not address:
        raise SenderRejected("no sender address")
    if require_auth:
        results = " ".join(str(v).lower() for v in msg.get_all("Authentication-Results", []))
        if "dkim=pass" not in results and "spf=pass" not in results:
            raise SenderRejected("sender could not be authenticated (no SPF/DKIM pass)")
    body_part = msg.get_body(preferencelist=("plain", "html"))
    text = body_part.get_content() if body_part else ""
    if body_part is not None and body_part.get_content_type() == "html":
        text = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>|<br\s*/?>|</p>", "\n", text))
    typed, quoted = split_quoted(text)
    files = []
    for part in msg.iter_attachments():
        data = part.get_payload(decode=True)
        if data and part.get_filename():
            files.append((part.get_filename(), data))
    return Inbound("email", address, typed, subject=str(msg.get("Subject", "")).strip(),
                   quoted=quoted, external_id=str(msg.get("Message-ID", "")).strip(), attachments=files)


# ===================================================================== WhatsApp
def verify_whatsapp_challenge(params: dict[str, str], verify_token: str) -> str | None:
    """Meta's GET handshake: return the challenge only for the right token."""
    if (verify_token and params.get("hub.mode") == "subscribe"
            and hmac.compare_digest(params.get("hub.verify_token", ""), verify_token)):
        return params.get("hub.challenge", "")
    return None


def verify_whatsapp_signature(body: bytes, header: str, app_secret: str) -> bool:
    if not app_secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def parse_whatsapp_payload(payload: dict[str, Any]) -> list[Inbound]:
    """Text messages only; media/location etc. get a plain 'send text' reply."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                sender = re.sub(r"\D", "", m.get("from", ""))
                if not sender:
                    continue
                if m.get("type") == "text":
                    text = m.get("text", {}).get("body", "")
                else:
                    text = ""  # engine answers with help text
                out.append(Inbound("whatsapp", sender, text, external_id=m.get("id", "")))
    return out


# ===================================================================== outbound
def send_email_smtp(cfg: ChannelConfig, address: str, subject: str, body: str,
                    attachments: list[str]) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.mail_from or cfg.smtp_user, address, subject or "OfficeMind"
    msg.set_content(body)
    for path in attachments:
        file = Path(path)
        if not file.is_file():
            continue
        kind, _ = mimetypes.guess_type(file.name)
        main, sub = (kind or "application/octet-stream").split("/", 1)
        msg.add_attachment(file.read_bytes(), maintype=main, subtype=sub, filename=file.name.split("_", 1)[-1])
    try:
        context = ssl.create_default_context()
        if cfg.smtp_security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=30, context=context)
        else:
            server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=30)
            if cfg.smtp_security == "starttls":
                server.starttls(context=context)
        with server:
            if cfg.smtp_user:
                server.login(cfg.smtp_user, cfg.secrets.get("smtp_password", ""))
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise DeliveryError(f"SMTP: {exc}") from exc


def send_whatsapp_cloud(cfg: ChannelConfig, address: str, body: str, opener=urllib.request.urlopen) -> None:
    """Free-form text. WhatsApp only allows this within 24 h of the person's last message;
    outside that window the API refuses and the outbox keeps the error for the admin."""
    request = urllib.request.Request(
        f"{GRAPH_URL}/{cfg.whatsapp_phone_id}/messages",
        data=json.dumps({"messaging_product": "whatsapp", "to": address, "type": "text",
                         "text": {"body": body[:4000]}}).encode(),
        headers={"Authorization": f"Bearer {cfg.secrets['whatsapp_token']}",
                 "Content-Type": "application/json"})
    try:
        with opener(request, timeout=30):
            pass
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200] if hasattr(exc, "read") else ""
        raise DeliveryError(f"WhatsApp HTTP {exc.code}: {detail}") from exc
    except OSError as exc:
        raise DeliveryError(f"WhatsApp: {exc}") from exc


class Dispatcher:
    """Sends queued outbox rows; failures retry with a growing delay, then stay 'failed'."""

    def __init__(self, store: OrgStore, email_sender: Callable[[str, str, str, list[str]], None] | None,
                 whatsapp_sender: Callable[[str, str], None] | None):
        self.store, self.email_sender, self.whatsapp_sender = store, email_sender, whatsapp_sender

    def flush(self, limit: int = 50) -> tuple[int, int]:
        sent = failed = 0
        for row in self.store.due_outbox(limit):
            try:
                if row["channel"] == "email" and self.email_sender:
                    self.email_sender(row["address"], row["subject"], row["body"], row["attachments"])
                elif row["channel"] == "whatsapp" and self.whatsapp_sender:
                    note = "\n\n(Files were sent by email.)" if row["attachments"] else ""
                    self.whatsapp_sender(row["address"], row["body"] + note)
                else:
                    raise DeliveryError(f"{row['channel']} delivery isn't configured")
                self.store.mark_sent(row["id"])
                sent += 1
            except DeliveryError as exc:
                attempts = row["attempts"] + 1
                retry = None if attempts >= MAX_ATTEMPTS else (
                    self.store.now() + timedelta(minutes=2 * attempts)).isoformat(timespec="seconds")
                self.store.mark_failed(row["id"], str(exc), retry)
                failed += 1
        return sent, failed


# ===================================================================== IMAP polling
def poll_imap(cfg: ChannelConfig, handle: Callable[[Inbound], None], store: OrgStore,
              connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> int:
    """Fetch unseen mail, hand each to ``handle`` and mark it read. Returns messages handled."""
    handled = 0
    box = connect(cfg.imap_host, cfg.imap_port)
    try:
        box.login(cfg.imap_user, cfg.secrets["imap_password"])
        box.select(cfg.imap_folder)
        _, data = box.search(None, "UNSEEN")
        for number in data[0].split():
            _, parts = box.fetch(number, "(BODY.PEEK[])")
            raw = parts[0][1]
            try:
                handle(parse_inbound_email(raw, cfg.require_mail_auth))
            except SenderRejected as exc:
                store.audit("system", "email_rejected", detail=str(exc))
            box.store(number, "+FLAGS", "\\Seen")
            handled += 1
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return handled
