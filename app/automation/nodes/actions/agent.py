from ..legacy import LegacyNode


class AgentNode(LegacyNode):
    """An optional AI step. The workflow runs without it; insert it only when needed."""

    type = "ai_agent"
    profile = "agent"
    category = "action"
