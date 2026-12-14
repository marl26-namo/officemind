from ..legacy import LegacyNode


class MailboxNode(LegacyNode):
    """Read messages from the project mailbox (never marks mail read in a test run)."""

    type = "email_read"
    profile = "mailbox"
    category = "action"
