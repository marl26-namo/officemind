from ..legacy import LegacyNode


class ConditionNode(LegacyNode):
    """Branch on rules. Port 0 is the true branch, port 1 is the false branch."""

    type = "if"
    profile = "if"
    category = "logic"
