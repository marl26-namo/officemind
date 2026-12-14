from ..legacy import LegacyNode


class ScheduleTrigger(LegacyNode):
    """A clock starts the run (see engine/scheduler.py)."""

    type = "schedule"
    profile = "schedule"
    category = "trigger"
