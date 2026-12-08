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
    # Malawi mobile money and regional payment rails
    _app("tnm_mpamba", "TNM Mpamba", "Mobile Money", "Connect to TNM Mpamba merchant and payment APIs", "#e11d48", "M"),
    _app("airtel_money", "Airtel Money", "Mobile Money", "Connect to Airtel Money collections and disbursement APIs", "#dc2626", "A"),
    _app("mobile_money_api", "Mobile Money API", "Mobile Money", "Connect another mobile wallet provider using HTTP", "#d97706", "M"),
    # Banking
    _app("national_bank_mw", "National Bank of Malawi", "Online Banking", "Connect supported business banking APIs", "#0f766e", "N"),
    _app("fdh_bank", "FDH Bank", "Online Banking", "Connect supported business banking APIs", "#2563eb", "F"),
    _app("standard_bank", "Standard Bank", "Online Banking", "Connect supported business banking APIs", "#0284c7", "S"),
    _app("online_banking_api", "Online Banking API", "Online Banking", "Connect a bank or open-banking provider", "#0f766e", "B"),
    # Databases
    _app("postgresql", "PostgreSQL", "Databases", "Connect PostgreSQL using a database URL", "#336791", "P"),
    _app("mysql", "MySQL", "Databases", "Connect MySQL using a database URL", "#4479a1", "M"),
    _app("sqlite", "SQLite", "Databases", "Connect a local SQLite database", "#64748b", "S"),
    _app("mongodb", "MongoDB", "Databases", "Connect MongoDB using a connection string", "#16a34a", "M"),
    _app("supabase", "Supabase", "Databases", "Connect Supabase database and REST endpoints", "#3ecf8e", "S"),
    # API-first online systems and messaging
    _app("http_api", "Custom HTTP API", "APIs", "Call online systems with HTTP methods, headers and JSON", "#0891b2", "API"),
    _app("webhook_api", "Webhook Endpoint", "APIs", "Receive events from external online systems", "#0d9488", "W"),
    _app("whatsapp", "WhatsApp Business", "Messaging", "Send templates and replies through the WhatsApp Business API", "#25d366", "W", True, True),
    _app("sms", "SMS Gateway", "Messaging", "Send and receive text messages through an API", "#6366f1", "S"),
    _app("telegram", "Telegram Bot", "Messaging", "Send alerts and messages using the Bot API", "#2aabee", "T"),
    _app("slack", "Slack", "Messaging", "Post messages to channels and teams", "#4a154b", "S"),
    _app("openai", "OpenAI", "AI", "Connect hosted AI models and embeddings", "#10a37f", "O"),
    _app("claude", "Anthropic Claude", "AI", "Connect Claude models and tools", "#d97757", "C"),
]


CATALOG = {i.key: i for i in _ITEMS}
CATEGORIES = ["Core", "Mobile Money", "Online Banking", "Databases", "APIs", "Online apps", "Messaging", "AI"]
# Groups that only exist once something is installed or added; the workflow
# picker shows them after the built-in categories.
DYNAMIC_CATEGORIES = ["Custom"]

# Online apps and MCP servers offered on the Integrations page. The URLs are placeholders:
# replace each with the real server address of the service you connect to.
ONLINE_PLUGINS = [
    OnlinePlugin("plugin_gmail", "Gmail", "Read and manage Gmail",
                 "https://mcp.example.com/gmail", "#d93025",
                 ("Read emails", "Send email", "Add label")),
    OnlinePlugin("plugin_gdrive", "Google Drive", "Drive, Docs, Sheets or Slides",
                 "https://mcp.example.com/drive", "#1a73e8",
                 ("Find file", "Read file", "Create document")),
    OnlinePlugin("plugin_gsheets", "Google Sheets", "Read, update and append spreadsheet rows",
                 "https://mcp.example.com/sheets", "#188038",
                 ("Read rows", "Append row", "Update cell")),
    OnlinePlugin("plugin_gcalendar", "Google Calendar", "Manage Google Calendar events",
                 "https://mcp.example.com/calendar", "#4285f4",
                 ("List events", "Create event")),
    OnlinePlugin("plugin_outlook", "Outlook Email", "Triage Outlook inboxes",
                 "https://mcp.example.com/outlook", "#0f6cbd",
                 ("Read inbox", "Send reply")),
    OnlinePlugin("plugin_github", "GitHub", "Triage PRs, issues, CI, and publishing",
                 "https://mcp.example.com/github", "#24292f",
                 ("List issues", "Comment on pull request", "Check CI status")),
    OnlinePlugin("plugin_booking", "Booking.com", "Search and book stays",
                 "https://mcp.example.com/booking", "#003b95",
                 ("Search stays",)),
]
