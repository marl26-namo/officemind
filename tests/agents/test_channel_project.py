"""Channel settings that live in the project, and the mail-service presets."""
import tempfile
import unittest

from app.agents import channels
from app.agents.channels import ChannelConfig, ChannelSecrets, MAIL_PROVIDERS, provider_preset
from app.agents.store import OrgStore
from app.services.backup import create_backup, restore_backup
from app.services.workspace import Workspace

PASSWORD = "correct horse battery 9!"


class MailProviders(unittest.TestCase):
    def test_gmail_fills_sending_and_receiving(self):
        cfg = ChannelConfig()
        cfg.apply_provider("Gmail")
        self.assertEqual((cfg.smtp_host, cfg.smtp_port, cfg.smtp_security),
                         ("smtp.gmail.com", 587, "starttls"))
        self.assertEqual((cfg.imap_host, cfg.imap_port, cfg.imap_security),
                         ("imap.gmail.com", 993, "ssl"))
        self.assertEqual(cfg.mail_provider, "Gmail")

    def test_every_preset_has_both_sides_and_help(self):
        for name in MAIL_PROVIDERS:
            preset = provider_preset(name)
            self.assertIn("smtp_host", preset, name)
            self.assertIn("imap_host", preset, name)
            self.assertTrue(preset.get("help"), name)

    def test_unknown_provider_changes_nothing(self):
        cfg = ChannelConfig(smtp_host="mail.example.test")
        cfg.apply_provider("No such mail")
        self.assertEqual(cfg.smtp_host, "mail.example.test")

    def test_missing_pieces_are_named(self):
        cfg = ChannelConfig(smtp_host="smtp.gmail.com", imap_host="imap.gmail.com",
                            smtp_user="me@gmail.com", imap_user="me@gmail.com")
        problems = cfg.mail_problems()
        self.assertTrue(any("SMTP password" in p for p in problems))
        self.assertTrue(any("IMAP password" in p for p in problems))
        cfg.secrets = {"smtp_password": "x", "imap_password": "x"}
        self.assertEqual(cfg.mail_problems(), [])

    def test_imap_starttls_uses_a_plain_connection(self):
        calls = []

        class Box:
            def starttls(self, context=None):
                calls.append("starttls")

        def plain(host, port):
            calls.append((host, port))
            return Box()
        original = channels.imaplib.IMAP4
        channels.imaplib.IMAP4 = plain
        try:
            channels.open_imap(ChannelConfig(imap_host="imap.gmail.com", imap_port=143,
                                             imap_security="starttls"))
        finally:
            channels.imaplib.IMAP4 = original
        self.assertEqual(calls, [("imap.gmail.com", 143), "starttls"])


class ProjectChannelSecrets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Workspace.create(self.tmp.name, "Acme", PASSWORD)
        self.store = OrgStore(self.ws.folder("agents") / "agents.db")
        self.addCleanup(self.store.close)

    def test_saved_secrets_unlock_the_config(self):
        cfg = ChannelConfig(smtp_host="smtp.gmail.com", smtp_user="me@gmail.com",
                            imap_host="imap.gmail.com", imap_user="me@gmail.com")
        cfg.save(self.store)
        ChannelSecrets(self.ws).save({"smtp_password": "app-pass", "imap_password": "app-pass"})
        loaded = ChannelConfig.load(self.store, workspace=self.ws)
        self.assertTrue(loaded.can_send_email)
        self.assertTrue(loaded.can_receive_email)
        self.assertEqual(loaded.secrets["smtp_password"], "app-pass")

    def test_secret_file_is_encrypted_on_disk(self):
        ChannelSecrets(self.ws).save({"smtp_password": "TOPSECRET"})
        raw = (self.ws.path / "credentials" / "channels.json").read_text(encoding="utf-8")
        self.assertNotIn("TOPSECRET", raw)

    def test_empty_value_keeps_the_saved_secret(self):
        store = ChannelSecrets(self.ws)
        store.save({"smtp_password": "first"})
        store.save({"smtp_password": ""})
        self.assertEqual(store.get("smtp_password"), "first")

    def test_a_backup_carries_the_secrets(self):
        ChannelSecrets(self.ws).save({"smtp_password": "app-pass"})
        ChannelConfig(smtp_host="smtp.gmail.com", smtp_user="me@gmail.com").save(self.store)
        path = create_backup(self.ws, self.ws.path.parent / "acme.omb")
        restored = restore_backup(path, PASSWORD, self.tmp.name + "/restored",
                                  folder_name="acme-restored")
        self.assertEqual(ChannelSecrets(restored).all()["smtp_password"], "app-pass")

    def test_old_place_is_used_when_the_project_has_nothing(self):
        loaded = ChannelConfig.load(self.store, secret_getter=lambda name: "env:" + name,
                                    workspace=self.ws)
        self.assertEqual(loaded.secrets["smtp_password"], "env:OFFICEMIND_SMTP_PASSWORD")


if __name__ == "__main__":
    unittest.main()
