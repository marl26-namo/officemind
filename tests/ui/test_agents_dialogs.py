import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.agents.channels import ChannelConfig
from app.agents.store import OrgStore
from app.ui.pages.agents_dialogs import ChannelsDialog


class ChannelsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.store = OrgStore()
        self.addCleanup(self.store.close)
        patcher = patch.object(ChannelConfig, "load",
                               side_effect=lambda _store, **_kw: ChannelConfig())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dialog = ChannelsDialog(self.store)
        self.addCleanup(self.dialog.deleteLater)

    def test_channel_settings_are_split_into_ordered_tabs(self):
        self.assertEqual(self.dialog.tabs.count(), 3)
        self.assertEqual(
            [self.dialog.tabs.tabText(i) for i in range(self.dialog.tabs.count())],
            ["1. Email out", "2. Email in", "3. Messaging"],
        )

    def test_mail_preset_fills_both_sides(self):
        index = self.dialog.provider.findData("Gmail")
        self.dialog.provider.setCurrentIndex(index)
        self.assertEqual(self.dialog.fields["smtp_host"].text(), "smtp.gmail.com")
        self.assertEqual(self.dialog.fields["imap_host"].text(), "imap.gmail.com")
        self.assertEqual(self.dialog.smtp_port.value(), 587)
        self.assertEqual(self.dialog.imap_port.value(), 993)
        self.assertTrue(self.dialog.provider_help.text())

    def test_settings_from_each_tab_are_saved(self):
        self.dialog.fields["smtp_host"].setText("smtp.example.test")
        self.dialog.fields["imap_host"].setText("imap.example.test")
        self.dialog.fields["whatsapp_phone_id"].setText("phone-123")
        self.dialog.fields["webhook_host"].setText("127.0.0.1")
        self.dialog.smtp_port.setValue(465)
        self.dialog.webhook_port.setValue(9000)
        self.dialog.accept()

        self.assertEqual(self.store.get_setting("channel.smtp_host"), "smtp.example.test")
        self.assertEqual(self.store.get_setting("channel.smtp_port"), "465")
        self.assertEqual(self.store.get_setting("channel.imap_host"), "imap.example.test")
        self.assertEqual(self.store.get_setting("channel.whatsapp_phone_id"), "phone-123")
        self.assertEqual(self.store.get_setting("channel.webhook_port"), "9000")


if __name__ == "__main__":
    unittest.main()
