from ..legacy import LegacyNode


class TaskNode(LegacyNode):
    """One office step in plain words. The run records it; an agent does it."""

    type = "task"
    profile = "task"
    category = "action"
