from ..legacy import LegacyNode


class ApprovalNode(LegacyNode):
    """Ask a person to approve. The branch pauses and the run status is ``waiting``."""

    type = "approval"
    profile = "approval"
    category = "logic"
