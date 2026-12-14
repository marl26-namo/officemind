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

# Mail services people use most. A preset fills the servers, ports and security so
# one click sets up sending (SMTP) and receiving (IMAP) for the same mailbox.
MAIL_PROVIDERS: dict[str, dict] = {
    "Gmail": {
        "smtp_host": "smtp.gmail.com", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "imap.gmail.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Turn on 2-Step Verification in your Google Account, then create an App "
                "password (Security → App passwords). Use that 16-letter password for both "
                "SMTP and IMAP. Your normal Google password will not work.",
    },
    "Google Workspace": {
        "smtp_host": "smtp.gmail.com", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "imap.gmail.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Same servers as Gmail. If the administrator turned 2-Step Verification off, "
                "the app password cannot be made; ask the administrator to allow SMTP and IMAP.",
    },
    "Outlook / Microsoft 365": {
        "smtp_host": "smtp.office365.com", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "outlook.office365.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Microsoft removed password sign-in for many mailboxes. If the login fails, "
                "the mailbox needs an app password or OAuth from the administrator.",
    },
    "Yahoo Mail": {
        "smtp_host": "smtp.mail.yahoo.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.mail.yahoo.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Make an App password in Yahoo Account Security, then use it here.",
    },
    "iCloud Mail": {
        "smtp_host": "smtp.mail.me.com", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "imap.mail.me.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Make an App-specific password in your Apple Account, then use it here.",
    },
    "Zoho Mail": {
        "smtp_host": "smtp.zoho.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.zoho.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Use an App-specific password from Zoho Accounts, not the login password.",
    },
    "Fastmail": {
        "smtp_host": "smtp.fastmail.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.fastmail.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Make an App password in Fastmail Settings → Privacy and Security.",
    },
    "Proton Mail (Bridge)": {
        "smtp_host": "127.0.0.1", "smtp_port": 1025, "smtp_security": "starttls",
        "imap_host": "127.0.0.1", "imap_port": 1143, "imap_security": "starttls",
        "help": "Start the Proton Mail Bridge app on this computer first. The Bridge shows the "
                "username and password to use here.",
    },
    "My own mail server": {
        "smtp_host": "", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "", "imap_port": 993, "imap_security": "ssl",
        "help": "Type the server names your mail host gave you. Port 465 is usually SSL, "
                "port 587 is STARTTLS, port 143 is STARTTLS and port 993 is SSL.",
    },
}


def provider_names() -> list[str]:
    return list(MAIL_PROVIDERS)


def provider_preset(name: str) -> dict:
    """Server settings for a named mail service (a copy, so edits stay local)."""
    return dict(MAIL_PROVIDERS.get(name) or {})
SECRET_NAMES = {"smtp_password": "OFFICEMIND_SMTP_PASSWORD", "imap_password": "OFFICEMIND_IMAP_PASSWORD",
                "approvals_password": "OFFICEMIND_APPROVALS_PASSWORD",
                "whatsapp_token": "OFFICEMIND_WHATSAPP_TOKEN",
                "whatsapp_app_secret": "OFFICEMIND_WHATSAPP_APP_SECRET",
                "whatsapp_verify_token": "OFFICEMIND_WHATSAPP_VERIFY_TOKEN"}


class DeliveryError(RuntimeError):
    pass


_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def email_address(value: str) -> str:
    """The address inside a header value, or '' when it is not a full email address."""
    address = parseaddr(str(value or ""))[1].strip()
    return address if _ADDRESS.match(address) else ""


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
    headers.setdefault("User-Agent", "OfficeMind")     # some firewalls refuse unnamed clients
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
    imap_security: str = "ssl"           # ssl (port 993) | starttls (port 143)
    mail_provider: str = ""              # which preset filled the servers
    require_mail_auth: bool = True        # reject mail without SPF/DKIM pass
    whatsapp_phone_id: str = ""
    messaging_integration_id: str = ""    # custom "Messaging channel" integration used for sending
    webhook_host: str = "127.0.0.1"
    webhook_port: int = 8765
    secrets: dict[str, str] = field(default_factory=dict)

    KEYS = ("smtp_host", "smtp_port", "smtp_security", "smtp_user", "mail_from", "imap_host",
            "imap_port", "imap_user", "imap_folder", "imap_security", "mail_provider",
            "require_mail_auth", "whatsapp_phone_id", "messaging_integration_id",
            "webhook_host", "webhook_port")

    @classmethod
    def load(cls, store: OrgStore, secret_getter: Callable[[str], str | None] | None = None,
             workspace=None) -> "ChannelConfig":
        """Read the channel settings.

        With a ``workspace``, the passwords and tokens come from the project itself
        (``credentials/channels.json``, encrypted), so a backup carries them. Without one,
        or when a value is still missing, the old places are used: an environment variable
        or Windows Credential Manager.
        """
        cfg = cls()
        for key in cls.KEYS:
            raw = store.get_setting(f"channel.{key}", "")
            if raw == "":
                continue
            default = getattr(cfg, key)
            setattr(cfg, key, (raw == "1") if isinstance(default, bool)
                    else int(raw) if isinstance(default, int) else raw)
        project = ChannelSecrets(workspace).all() if workspace is not None else {}
        getter = secret_getter or _default_secret_getter
        cfg.secrets = {k: str(project.get(k) or (getter(env) or ""))
                       for k, env in SECRET_NAMES.items()}
        return cfg

    def apply_provider(self, name: str) -> None:
        """Fill the mail servers from a preset (Gmail, Outlook, Yahoo ...)."""
        preset = provider_preset(name)
        if not preset:
            return
        self.mail_provider = name
        for key in ("smtp_host", "smtp_port", "smtp_security", "imap_host", "imap_port",
                    "imap_security"):
            if key in preset and preset[key] not in ("", None):
                setattr(self, key, preset[key])

    def save(self, store: OrgStore) -> None:
        for key in self.KEYS:
            value = getattr(self, key)
            store.set_setting(f"channel.{key}", ("1" if value else "0") if isinstance(value, bool) else str(value))

    @property
    def can_send_email(self) -> bool:
        return bool(self.smtp_host and (self.mail_from or self.smtp_user))

    @property
    def can_send_and_receive_email(self) -> bool:
        return self.can_send_email and self.can_receive_email

    def mail_problems(self) -> list[str]:
        """What still stops mail from working, in words a person can act on."""
        out = []
        if not self.smtp_host:
            out.append("Choose a mail service or type the SMTP server to send mail.")
        if not (self.mail_from or self.smtp_user):
            out.append("Enter the address agents send from, or the SMTP user.")
        if self.smtp_host and not self.secrets.get("smtp_password"):
            out.append("Save the SMTP password or app password.")
        if not self.imap_host:
            out.append("Type the IMAP server to receive mail.")
        if not self.imap_user:
            out.append("Enter the IMAP user (the mailbox agents read).")
        if self.imap_host and not self.secrets.get("imap_password"):
            out.append("Save the IMAP password or app password.")
        return out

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


class ChannelSecrets:
    """Channel passwords and tokens kept in the project, so a backup carries them.

    One encrypted record, ``credentials/channels.json``, holds every channel secret.
    It is sealed with the project key like the ``.flow`` files, so it is only readable
    while the project is open and it travels in its ``.omb`` backup.
    """

    RECORD = "channels"

    def __init__(self, workspace):
        from ..services.datastore import RecordStore
        self.workspace = workspace
        self.store = RecordStore(workspace, "credentials")

    def all(self) -> dict[str, str]:
        record = self.store.get(self.RECORD) if self.workspace is not None else None
        secrets = (record or {}).get("secrets") if isinstance(record, dict) else None
        return {str(k): str(v) for k, v in (secrets or {}).items() if v}

    def get(self, key: str) -> str:
        return self.all().get(key, "")

    def save(self, values: dict) -> None:
        """Store the given secrets. An empty value keeps the saved one."""
        if self.workspace is None:
            raise ValueError("Open a project before saving channel secrets.")
        merged = self.all()
        merged.update({str(k): str(v) for k, v in (values or {}).items() if str(v or "")})
        self.store.put({"id": self.RECORD, "kind": "channel-secrets", "secrets": merged})

    def forget(self, key: str) -> None:
        if self.workspace is None:
            return
        merged = self.all()
        merged.pop(key, None)
        self.store.put({"id": self.RECORD, "kind": "channel-secrets", "secrets": merged})

    def names(self) -> list[str]:
        return sorted(self.all())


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
                    attachments: list[str], html: str = "") -> None:
    """Plain text, plus an optional HTML part (used for approval buttons)."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.mail_from or cfg.smtp_user, address, subject or "OfficeMind"
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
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


def test_mail(cfg: ChannelConfig, address: str = "", send=None,
              connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> dict:
    """Try the saved mailbox: send one test email and log in to IMAP.

    Returns ``{"ok": bool, "lines": [words a person can read]}``. A failure in one part
    still tries the other part, so the person sees every problem at once.
    """
    address = str(address or cfg.mail_from or cfg.smtp_user or "").strip()
    lines: list[str] = []
    ok = True
    send = send or (lambda c, a, s, b: send_email_smtp(c, a, s, b, []))
    if not address:
        ok = False
        lines.append("Enter the address that receives the test email.")
    elif cfg.can_send_email:
        try:
            send(cfg, address, "OfficeMind test email",
                 "This is a test email from OfficeMind. If you see it, sending works.")
            lines.append(f"Test email sent to {address}.")
        except DeliveryError as exc:
            ok = False
            lines.append(f"Sending failed: {exc}")
    else:
        ok = False
        problems = cfg.mail_problems() or ["Enter the SMTP server and the sender address."]
        lines.append("Sending is not ready: " + " ".join(problems))
    if cfg.can_receive_email:
        box = None
        try:
            box = open_imap(cfg, connect)
            box.login(cfg.imap_user, cfg.secrets.get("imap_password", ""))
            box.select(cfg.imap_folder or "INBOX")
            lines.append(f"Reading works: logged in to {cfg.imap_host}.")
        except Exception as exc:                # noqa: BLE001 - shown as a test line
            ok = False
            lines.append(f"Reading failed: {exc}")
        finally:
            if box is not None:
                try:
                    box.logout()
                except Exception:
                    pass
    elif cfg.imap_host:
        ok = False
        lines.append("Reading is not ready: enter the IMAP user and save its password.")
    return {"ok": ok, "lines": lines or ["No mailbox is set up yet."]}


def test_message(cfg: ChannelConfig, address: str = "",
                 send=None) -> dict:
    """Send one test message through WhatsApp or the custom messaging channel."""
    address = str(address or "").strip()
    if not address:
        return {"ok": False, "lines": ["Enter the phone number that receives the test message."]}
    if send is None:
        if cfg.can_use_custom_messaging:
            send = lambda a, b: send_via_integration(cfg.messaging_integration_id, a, b)
        elif cfg.can_use_whatsapp:
            send = lambda a, b: send_whatsapp_cloud(cfg, a, b)
        else:
            return {"ok": False, "lines": ["Messaging is not ready: add the WhatsApp phone "
                                            "number ID and token, or choose a messaging "
                                            "integration."]}
    try:
        send(address, "OfficeMind test message. If you see it, messaging works.")
    except DeliveryError as exc:
        return {"ok": False, "lines": [f"Sending failed: {exc}"]}
    except Exception as exc:                    # noqa: BLE001 - shown as a test line
        return {"ok": False, "lines": [f"Sending failed: {exc}"]}
    return {"ok": True, "lines": [f"Test message sent to {address}."]}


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
def open_imap(cfg: ChannelConfig, connect: Callable[..., Any] = imaplib.IMAP4_SSL):
    """An IMAP connection with the security the person chose (SSL or STARTTLS)."""
    if str(cfg.imap_security).lower() == "starttls":
        box = imaplib.IMAP4(cfg.imap_host, cfg.imap_port)
        box.starttls(context=ssl.create_default_context())
        return box
    return connect(cfg.imap_host, cfg.imap_port)


def _as_bytes(value) -> bytes:
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf-8", "replace")


def idle_wait(cfg: ChannelConfig, seconds: int = 25,
              connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> str:
    """Wait on the server with IMAP IDLE until new mail arrives.

    Returns ``"new"`` when the server reports a new message, ``"timeout"`` when the
    wait ended with no change, and ``"unsupported"`` when the server or the library
    cannot idle. The caller then keeps polling, so mail still arrives on every
    provider. Never raises.
    """
    if not cfg.can_receive_email:
        return "unsupported"
    box = None
    try:
        box = open_imap(cfg, connect)
        box.login(cfg.imap_user, cfg.secrets["imap_password"])
        box.select(cfg.imap_folder or "INBOX")
        tag = box._new_tag()                  # noqa: SLF001 - imaplib has no idle()
        box.send(tag + b" IDLE\r\n")
        answer = box.readline()
        if answer is None or b"idling" not in _as_bytes(answer).lower():
            return "unsupported"
        sock = box.sock
        previous = sock.gettimeout()
        sock.settimeout(max(1, int(seconds)))
        try:
            while True:
                line = box.readline()
                if not line:
                    return "timeout"
                text = _as_bytes(line).upper()
                if b"EXISTS" in text or b"RECENT" in text or b"FETCH" in text:
                    return "new"
        except OSError:                       # includes socket.timeout
            return "timeout"
        finally:
            sock.settimeout(previous)
    except Exception:                         # noqa: BLE001 - polling is the fallback
        return "unsupported"
    finally:
        if box is not None:
            try:
                box.send(b"DONE\r\n")
                box.logout()
            except Exception:
                pass


def fetch_mail(cfg: ChannelConfig, limit: int = 10, unread_only: bool = True,
               mark_read: bool = True, folder: str = "",
               connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> list[dict]:
    """Read messages from the project mailbox for a workflow step.

    Returns plain dicts, so the result can be written into a run record or a
    ``{{mail}}`` template. Attachments are listed by name only.
    """
    box = open_imap(cfg, connect)
    out: list[dict] = []
    try:
        box.login(cfg.imap_user, cfg.secrets["imap_password"])
        box.select(folder or cfg.imap_folder or "INBOX")
        _, data = box.search(None, "UNSEEN" if unread_only else "ALL")
        numbers = data[0].split()[-max(1, int(limit)):]
        for number in numbers:
            _, parts = box.fetch(number, "(BODY.PEEK[])")
            raw = parts[0][1]
            msg = message_from_bytes(raw, policy=policy.default)
            part = msg.get_body(preferencelist=("plain", "html"))
            text = part.get_content() if part else ""
            if part is not None and part.get_content_type() == "html":
                text = re.sub(r"<[^>]+>", " ", re.sub(
                    r"(?is)<(script|style).*?</\1>|<br\s*/?>|</p>", "\n", text))
            out.append({
                "from": normalize_email(parseaddr(str(msg.get("From", "")))[1]),
                "to": normalize_email(parseaddr(str(msg.get("To", "")))[1]),
                "subject": str(msg.get("Subject", "")).strip(),
                "date": str(msg.get("Date", "")).strip(),
                "text": split_quoted(text)[0],
                "external_id": str(msg.get("Message-ID", "")).strip(),
                "attachments": [p.get_filename() for p in msg.iter_attachments() if p.get_filename()],
            })
            if mark_read:
                box.store(number, "+FLAGS", "\\Seen")
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return out


def load_from_workspace(workspace) -> ChannelConfig:
    """The channel settings of a project, for a workflow run (mail steps use them)."""
    if workspace is None:
        return ChannelConfig()
    from .store import OrgStore
    database = Path(workspace.path) / "agents" / "agents.db"
    store = OrgStore(database) if database.exists() else OrgStore(":memory:")
    try:
        return ChannelConfig.load(store, workspace=workspace)
    finally:
        store.close()


def poll_imap(cfg: ChannelConfig, handle: Callable[[Inbound], None], store: OrgStore,
              connect: Callable[..., Any] = imaplib.IMAP4_SSL) -> int:
    """Fetch unseen mail, hand each to ``handle`` and mark it read. Returns messages handled."""
    handled = 0
    box = open_imap(cfg, connect)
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
