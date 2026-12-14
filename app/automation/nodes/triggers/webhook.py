from ..legacy import LegacyNode


class WebhookTrigger(LegacyNode):
    """An incoming HTTP request starts the run."""

    type = "webhook"
    profile = "webhook"
    category = "trigger"
