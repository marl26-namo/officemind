from ..legacy import LegacyNode


class IntegrationNode(LegacyNode):
    """A saved integration: its connection and one or more endpoints.

    The node type is the integration key, not a fixed name, so new integrations need
    no change to the engine.
    """

    profile = "integration"
    category = "integration"
