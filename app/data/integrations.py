"""Catalog of nodes / integrations shown in the marketplace and on the canvas."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Integration:
    key: str
    name: str
    category: str
    desc: str
    color: str = "#6b7280"
    mono: str = ""
    glyph: str = "bolt"
    core: bool = False
    trigger: bool = False
    outputs: tuple = ("",)
    connected: bool = False
    # Filled in for plugins and custom integrations registered at runtime.
    kind: str = ""              # integration type, e.g. "MCP server"
    url: str = ""               # remote server / endpoint shown to the person
    actions: tuple = ()         # what a workflow node can do with it
    dynamic: bool = False       # added at runtime (installed plugin or custom)
    icon: str = ""              # optional filename in assets/nodes_icons


@dataclass(frozen=True)
class OnlinePlugin:
    """A plugin that lives on a remote server (for example an MCP server)."""
    key: str
    name: str
    desc: str
    url: str
    color: str
    actions: tuple


def _app(key, name, cat, desc, color, mono=None, connected=False, trigger=False):
    return Integration(key, name, cat, desc, color, mono or name[0],
                       connected=connected, trigger=trigger)


def _core(key, name, desc, glyph, color, trigger=False, outputs=("",)):
    return Integration(key, name, "Core", desc, color, "", glyph, True, trigger, outputs)


_ITEMS = [
    # Core workflow building blocks
    _core("manual", "Manual trigger", "Run the flow with a button click", "play", "#ff6d5a", True),
    _core("schedule", "Schedule", "Run every day, hour or custom interval", "clock", "#a78bfa", True),
    _core("webhook", "Webhook", "Run when an HTTP request arrives", "link", "#60a5fa", True),
    _core("http", "HTTP Request", "Call any REST API", "globe", "#34d399"),
    _core("code", "Code", "Transform data with Python or JavaScript", "code", "#fbbf24"),
    _core("if", "If", "Route items down true / false branches", "branch", "#34d399", outputs=("true", "false")),
    _core("ai_agent", "AI Agent", "Let an AI plan and use tools to finish a task", "bot", "#ff6d5a"),
    _core("approval", "Wait for approval", "Pause until a person approves", "check", "#fbbf24"),
]


CATALOG = {i.key: i for i in _ITEMS}
CATEGORIES = ["Core"]
# Groups that only exist once something is installed or added; the workflow
# picker shows them after the built-in categories.
DYNAMIC_CATEGORIES = ["Custom"]

# No online plugins ship with the app: every integration is added by the person as a custom one.
ONLINE_PLUGINS: list[OnlinePlugin] = []
