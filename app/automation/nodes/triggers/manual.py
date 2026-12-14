from ..legacy import LegacyNode


class ManualTrigger(LegacyNode):
    """A person presses Run. Optional sample fields become the first data."""

    type = "manual"
    profile = "manual"
    category = "trigger"
