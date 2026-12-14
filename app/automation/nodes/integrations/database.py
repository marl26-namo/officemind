from ..legacy import LegacyNode


class DatabaseNode(LegacyNode):
    """A database step (a saved connection and a query)."""

    type = "db_query"
    profile = "database"
    category = "integration"


class HealthCheckNode(LegacyNode):
    """The Database step used by the approval API: checks the address and the table."""

    type = "db_data"
    profile = "data"
    category = "integration"
