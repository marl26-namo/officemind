"""Permission policy, approval queue and audit log shared by MCP servers.

The server processes (started by an AI client such as Claude Desktop) and the
OfficeMind app communicate only through plain files in the MCP home folder,
so no network port is opened and no extra dependency is required.
"""
from .approvals import (
    app_online, decide, list_pending, request_approval, touch_heartbeat,
)
from .audit import log_event, tail_events
from .guard import AccessDenied, Guard, classify, install
from .paths import mcp_home
from .policy import (
    CATEGORIES, DEFAULT_MODES, MODES, load_policy, save_policy, server_policy,
)

__all__ = [
    "AccessDenied", "CATEGORIES", "DEFAULT_MODES", "Guard", "MODES",
    "app_online", "classify", "decide", "install", "list_pending",
    "load_policy", "log_event", "mcp_home", "request_approval", "save_policy",
    "server_policy", "tail_events", "touch_heartbeat",
]
