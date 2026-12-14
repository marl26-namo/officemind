from ..legacy import LegacyNode


class EmailNode(LegacyNode):
    """Send an email through the project mailbox, with files made earlier in the run."""

    type = "email_send"
    profile = "email"
    category = "action"


class ChannelEmailNode(LegacyNode):
    """A ready Gmail/Outlook-style channel: send or read mail."""

    profile = "channel_email"
    category = "action"


class ChannelMessageNode(LegacyNode):
    """A ready messaging channel (WhatsApp or a custom messaging integration)."""

    profile = "channel_message"
    category = "action"
