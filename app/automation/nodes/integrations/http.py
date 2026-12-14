from ..legacy import LegacyNode


class HttpNode(LegacyNode):
    """One HTTP request, built from the node settings and the run data."""

    type = "http"
    profile = "http"
    category = "integration"
