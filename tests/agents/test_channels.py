import hashlib
import hmac
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from email.message import EmailMessage

from app.agents import channels
from app.agents.channels import (ChannelConfig, Dispatcher, DeliveryError, SenderRejected,
                                 parse_inbound_email, parse_whatsapp_payload, poll_imap,
                                 verify_whatsapp_challenge, verify_whatsapp_signature)
from app.agents.engine import Engine
from app.agents.runtime import AgentRuntime
from app.agents.store import OrgStore, normalize_phone
from app.agents.workflows import template_for


def make_mail(sender="tiya@acme.test", body="I need leave on 14 Dec", auth="mx; spf=pass", attach=True):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = f"Tiya <{sender}>", "agent@acme.test", "Leave", "<1@x>"
    if auth:
        m["Authentication-Results"] = auth
    m.set_content(body)
    if attach:
        m.add_attachment(b"hello", maintype="application", subtype="pdf", filename="a.pdf")
    return m.as_bytes()


class EmailParsing(unittest.TestCase):
    def test_parses_sender_text_quote_and_attachment(self):
        raw = make_mail(body="Forward to Mary\n\nOn Mon, 7 Dec 2026, Bob wrote:\n> original text\n> more")
        msg = parse_inbound_email(raw)
        self.assertEqual((msg.sender, msg.subject, msg.text), ("tiya@acme.test", "Leave", "Forward to Mary"))
        self.assertIn("original text", msg.quoted)
        self.assertEqual([n for n, _ in msg.attachments], ["a.pdf"])

    def test_unauthenticated_mail_rejected_unless_disabled(self):
        with self.assertRaises(SenderRejected):
            parse_inbound_email(make_mail(auth=None))
        with self.assertRaises(SenderRejected):
            parse_inbound_email(make_mail(auth="mx; spf=fail; dkim=fail"))
        self.assertEqual(parse_inbound_email(make_mail(auth=None), require_auth=False).sender, "tiya@acme.test")

    def test_signature_stripped(self):
        self.assertEqual(channels.split_quoted("Approve LV-1\n-- \nTiya\nSecretary")[0], "Approve LV-1")


class WhatsApp(unittest.TestCase):
    def test_challenge_and_signature(self):
        ok = {"hub.mode": "subscribe", "hub.verify_token": "tok", "hub.challenge": "123"}
        self.assertEqual(verify_whatsapp_challenge(ok, "tok"), "123")
        self.assertIsNone(verify_whatsapp_challenge({**ok, "hub.verify_token": "bad"}, "tok"))
        self.assertIsNone(verify_whatsapp_challenge(ok, ""))
        body = b'{"a":1}'
        good = "sha256=" + hmac.new(b"sec", body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_whatsapp_signature(body, good, "sec"))
        self.assertFalse(verify_whatsapp_signature(body, good, "other"))
        self.assertFalse(verify_whatsapp_signature(body, "", "sec"))
        self.assertFalse(verify_whatsapp_signature(body, good, ""))

    def test_payload_parsing(self):
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "265888111222", "id": "wamid.1", "type": "text", "text": {"body": "help"}},
            {"from": "265888111222", "id": "wamid.2", "type": "image"}]}}]}]}
        msgs = parse_whatsapp_payload(payload)
        self.assertEqual([(m.sender, m.text, m.external_id) for m in msgs],
                         [("265888111222", "help", "wamid.1"), ("265888111222", "", "wamid.2")])

    def test_phone_normalisation(self):
        self.assertEqual(normalize_phone("+265 (888) 111-222"), "265888111222")
        self.assertEqual(normalize_phone("00265888111222"), "265888111222")


class Org(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = datetime(2026, 12, 7, 9)
        self.store = OrgStore(f"{self.tmp.name}/o.db", clock=lambda: self.now)
        self.addCleanup(self.store.close)
        boss = self.store.save_employee(name="Boss", position="Manager", email="boss@acme.test",
                                        phone="265999000111", channel="whatsapp")
        self.sec = self.store.save_employee(name="Tiya", position="Secretary", email="tiya@acme.test",
                                            phone="265888111222", manager_id=boss, channel="both",
                                            annual_leave_days=10)
        self.store.create_agent(self.sec, "Secretary", template_for("Secretary"))


class DispatcherTests(Org):
    def test_sends_and_retries_then_fails(self):
        self.store.enqueue(self.sec, "email", "tiya@acme.test", "hi", "s")
        self.store.enqueue(self.sec, "whatsapp", "265888111222", "hi")
        sent = []

        def flaky(*a):
            raise DeliveryError("smtp down")
        d = Dispatcher(self.store, flaky, lambda to, body: sent.append(to))
        self.assertEqual(d.flush(), (1, 1))
        self.assertEqual(self.store.due_outbox(), [])           # backed off
        for _ in range(2):
            self.now = self.now.replace(hour=self.now.hour + 1)
            d.flush()
        states = {r["channel"]: r["status"] for r in self.store.list_outbox()}
        self.assertEqual(states, {"email": "failed", "whatsapp": "sent"})
        self.assertIn("smtp down", [r for r in self.store.list_outbox() if r["channel"] == "email"][0]["error"])

    def test_unconfigured_channel_is_an_error_not_a_silent_drop(self):
        self.store.enqueue(self.sec, "email", "tiya@acme.test", "hi")
        Dispatcher(self.store, None, None).flush()
        self.assertIn("isn't configured", self.store.list_outbox()[0]["error"])

    def test_whatsapp_http_error_becomes_delivery_error(self):
        cfg = ChannelConfig(whatsapp_phone_id="1", secrets={"whatsapp_token": "t"})

        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, None)
        with self.assertRaises(DeliveryError):
            channels.send_whatsapp_cloud(cfg, "265888111222", "x", opener=opener)

    def test_config_roundtrip_keeps_secrets_out_of_store(self):
        cfg = ChannelConfig(smtp_host="smtp.x", smtp_port=465, require_mail_auth=False, whatsapp_phone_id="9")
        cfg.save(self.store)
        loaded = ChannelConfig.load(self.store, secret_getter=lambda name: "S-" + name)
        self.assertEqual((loaded.smtp_host, loaded.smtp_port, loaded.require_mail_auth), ("smtp.x", 465, False))
        self.assertEqual(loaded.secrets["smtp_password"], "S-OFFICEMIND_SMTP_PASSWORD")
        self.assertFalse(any("S-OFFICEMIND" in (self.store.get_setting(k) or "")
                             for k in ("channel.smtp_host", "channel.smtp_user")))


class FakeIMAP:
    def __init__(self, raw):
        self.raw, self.seen = raw, []

    def login(self, *a): pass
    def select(self, *a): pass
    def search(self, *a): return "OK", [b"1"]
    def fetch(self, n, what): return "OK", [(b"1", self.raw)]
    def store(self, n, op, flag): self.seen.append(n)
    def logout(self): pass


class Poller(Org):
    def test_poll_handles_good_mail_and_audits_spoofed(self):
        cfg = ChannelConfig(imap_host="h", imap_user="u", secrets={"imap_password": "p"})
        engine, handled = Engine(self.store), []
        box = FakeIMAP(make_mail())
        n = poll_imap(cfg, lambda m: (handled.append(m), engine.handle_inbound(m)), self.store, lambda *a: box)
        self.assertEqual((n, len(handled), box.seen), (1, 1, [b"1"]))
        self.assertEqual(self.store.get_request(1)["kind"], "leave")
        spoof = FakeIMAP(make_mail(auth=None))
        poll_imap(cfg, handled.append, self.store, lambda *a: spoof)
        self.assertEqual(len(handled), 1)
        self.assertEqual(self.store.list_audit(1)[0]["action"], "email_rejected")


class Webhook(Org):
    def test_http_roundtrip(self):
        cfg = ChannelConfig(whatsapp_phone_id="1", webhook_port=0,
                            secrets={"whatsapp_token": "t", "whatsapp_app_secret": "sec",
                                     "whatsapp_verify_token": "vt"})
        rt = AgentRuntime(self.store, cfg)
        rt.start()
        self.addCleanup(rt.stop)
        base = f"http://127.0.0.1:{rt.port}/webhook/whatsapp"
        with urllib.request.urlopen(f"{base}?hub.mode=subscribe&hub.verify_token=vt&hub.challenge=42") as r:
            self.assertEqual(r.read(), b"42")
        with self.assertRaises(urllib.error.HTTPError) as bad:
            urllib.request.urlopen(f"{base}?hub.mode=subscribe&hub.verify_token=no&hub.challenge=42")
        self.assertEqual(bad.exception.code, 403)

        body = json.dumps({"entry": [{"changes": [{"value": {"messages": [
            {"from": "265888111222", "id": "w1", "type": "text",
             "text": {"body": "I need leave on 14 Dec"}}]}}]}]}).encode()

        def post(sig):
            req = urllib.request.Request(base, data=body, headers={"X-Hub-Signature-256": sig})
            return urllib.request.urlopen(req)
        with self.assertRaises(urllib.error.HTTPError) as forged:
            post("sha256=" + "0" * 64)
        self.assertEqual(forged.exception.code, 403)
        self.assertEqual(self.store.list_requests(), [])
        good = "sha256=" + hmac.new(b"sec", body, hashlib.sha256).hexdigest()
        self.assertEqual(post(good).status, 200)
        post(good)  # Meta retry: must not create a second request
        self.assertEqual(len(self.store.list_requests()), 1)


if __name__ == "__main__":
    unittest.main()


class CustomMessagingTests(unittest.TestCase):
    def tearDown(self):
        channels.register_messaging([])

    def test_custom_messaging_integration_sends_with_template_and_auth(self):
        channels.register_messaging([{
            "id": "custom_sms", "name": "Any SMS", "type": "Messaging channel",
            "config": {"url": "https://sms.example.test/send", "auth": "Bearer token",
                       "token": "T", "body": '{"phone": "{{to}}", "text": "{{message}}"}'}}])
        seen = {}

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return b"{}"

        def opener(request, timeout=0):
            seen["url"], seen["body"] = request.full_url, json.loads(request.data)
            seen["auth"] = request.get_header("Authorization")
            return Resp()
        channels.send_via_integration("custom_sms", "265888", 'Hi "you"', opener)
        self.assertEqual(seen["body"], {"phone": "265888", "text": 'Hi "you"'})
        self.assertEqual(seen["auth"], "Bearer T")
        cfg = channels.ChannelConfig(messaging_integration_id="custom_sms")
        self.assertTrue(cfg.can_message)
        with self.assertRaises(channels.DeliveryError):
            channels.send_via_integration("missing", "1", "x", opener)


class AgentAIProviderTests(unittest.TestCase):
    def test_agent_can_be_linked_to_an_ai_provider(self):
        from app.agents.store import OrgStore
        from app.agents.workflows import template_for
        store = OrgStore(":memory:")
        emp = store.save_employee(name="Sam", position="Secretary", email="s@example.com")
        agent_id = store.create_agent(emp, "Secretary", template_for("Secretary"),
                                      ai_provider_id="custom_ai")
        self.assertEqual(store.get_agent(agent_id)["ai_provider_id"], "custom_ai")
        store.set_agent_ai_provider(agent_id, "")
        self.assertEqual(store.get_agent(agent_id)["ai_provider_id"], "")
