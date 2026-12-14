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


def _core(key, name, desc, glyph, color, trigger=False, outputs=("",), cat="Actions"):
    # One input and one output, like Activepieces. Only a condition splits the line.
    return Integration(key, name, cat, desc, color, "", glyph, True, trigger, outputs)


def _tool(key, name, cat, desc, glyph, color):
    """A built-in node that does real work with the project's files or database."""
    return Integration(key, name, cat, desc, color, "", glyph, True, False, ("",))


_ITEMS = [
    # ------------------------------------------------------------------ triggers
    _core("manual", "Manual trigger", "Run the flow with a button click", "play", "#ff6d5a",
          True, outputs=("",), cat="Triggers"),
    _core("schedule", "Schedule", "Run every day, hour or custom interval", "clock", "#a78bfa",
          True, outputs=("",), cat="Triggers"),
    _core("webhook", "Webhook", "Run when an HTTP request arrives", "link", "#60a5fa",
          True, outputs=("",), cat="Triggers"),
    _core("email_trigger", "Email trigger", "Run when the project mailbox receives mail",
          "inbox", "#60a5fa", True, outputs=("",), cat="Triggers"),
    _core("db_event", "Database event trigger", "Run from rows in a local database",
          "database", "#a78bfa", True, outputs=("",), cat="Triggers"),
    _core("file_event", "File trigger", "Run when a file arrives in a folder",
          "folder", "#fbbf24", True, outputs=("",), cat="Triggers"),

    # ------------------------------------------------------------------- actions
    _core("http", "HTTP Request", "Call any REST API", "globe", "#34d399", cat="Actions"),
    _core("email_send", "Send email", "Send a message from the project's mailbox", "send",
          "#60a5fa", cat="Actions"),
    _core("email_read", "Read mailbox", "Fetch new mail from the project's mailbox", "inbox",
          "#60a5fa", cat="Actions"),
    _core("task", "Step", "A plain step in words, done by the agent", "check", "#94a3b8",
          cat="Actions"),
    _tool("doc_word", "Word document", "Actions",
          "Create, read, update or copy a .docx file", "note", "#3b82f6"),
    _tool("doc_pdf", "PDF document", "Actions",
          "Create, read, add a page to or copy a .pdf file", "file", "#ef4444"),
    _tool("doc_excel", "Excel sheet", "Actions",
          "Create, read, add rows, update cells or copy a .xlsx file", "table", "#22c55e"),
    _tool("db_data", "Database", "Actions",
          "Connects approvals to your online API", "database", "#a78bfa"),

    # --------------------------------------------------------------------- logic
    _core("if", "If", "Route items down true / false branches", "branch", "#34d399",
          outputs=("true", "false"), cat="Logic"),
    _core("switch", "Switch", "Route items by value to case 1, case 2 or else", "branch",
          "#34d399", outputs=("case 1", "case 2", "else"), cat="Logic"),
    _core("merge", "Merge", "Join branches into one list or object", "branch", "#60a5fa",
          cat="Logic"),
    _core("filter", "Filter", "Keep only the items that match", "filter", "#22c55e",
          cat="Logic"),
    _core("loop", "Loop / Iterate", "Run the next steps once for every item", "refresh",
          "#fbbf24", outputs=("each item", "done"), cat="Logic"),
    _core("sub_workflow", "Sub-workflow", "Run another workflow as one step", "layers",
          "#a78bfa", cat="Logic"),
    _core("wait", "Wait / Delay", "Pause the run for a number of seconds", "clock",
          "#94a3b8", cat="Logic"),
    _core("compare", "Compare", "Compare two values and save the answer", "calc", "#34d399",
          cat="Logic"),
    _core("stop", "Stop workflow", "End the run with success or an error", "stop",
          "#ef4444", cat="Logic"),
    _core("error_handler", "Error handling", "Give later steps fallback values", "alert",
          "#fbbf24", cat="Logic"),
    _core("approval", "Wait for approval", "Pause until a person approves", "check",
          "#fbbf24", cat="Logic"),

    # -------------------------------------------------------- data transformation
    _core("code", "Code", "Transform data with Python", "code", "#fbbf24",
          cat="Data transformation"),
    _core("set_variables", "Set variables", "Create named values for later steps", "pen",
          "#a78bfa", cat="Data transformation"),
    _core("edit_fields", "Edit fields", "Change, add or clear fields", "pen", "#60a5fa",
          cat="Data transformation"),
    _core("map_data", "Map data", "Rename fields or build new objects", "list", "#34d399",
          cat="Data transformation"),
    _core("convert_json", "Convert JSON", "Turn JSON text into data or back", "code",
          "#fbbf24", cat="Data transformation"),
    _core("aggregate", "Aggregate", "Count, sum or collect values", "calc", "#22c55e",
          cat="Data transformation"),
    _core("split_data", "Split data", "Split a list or text into parts", "list", "#60a5fa",
          cat="Data transformation"),
    _core("date_time", "Date and time", "Format, add to or compare dates", "clock",
          "#a78bfa", cat="Data transformation"),
    _core("text", "Text processing", "Clean, change or pick parts of text", "note",
          "#94a3b8", cat="Data transformation"),

    # ------------------------------------------------------------------------ AI
    _core("ai_agent", "AI Agent", "Let an AI plan and use tools to finish a task", "bot",
          "#ff6d5a", cat="AI"),
    _core("ai_generate", "AI text generation", "Write text with an AI provider", "sparkles",
          "#ff6d5a", cat="AI"),
    _core("ai_extract", "Information extraction", "Read named values from text", "scan",
          "#ff6d5a", cat="AI"),
    _core("ai_classify", "Classification", "Choose one category for a text", "tag",
          "#ff6d5a", cat="AI"),
    _core("ai_summarize", "Summarization", "Make a short summary of a text", "list",
          "#ff6d5a", cat="AI"),

    # ------------------------------------------------------- integration framework
    _core("mcp_client", "MCP Client", "Call the tools of a remote MCP server", "plug",
          "#7c3aed", cat="Integrations"),
    _core("slack", "Slack", "Post messages and read channels", "chat", "#4a154b",
          cat="Integrations"),
    _core("github", "GitHub", "Create, comment and read issues", "code", "#24292f",
          cat="Integrations"),
    _core("notion", "Notion", "Create pages, query databases and search", "note",
          "#111111", cat="Integrations"),
    _core("gmail", "Gmail", "Send, read and search email", "mail", "#ea4335",
          cat="Integrations"),
    _core("google_sheets", "Google Sheets", "Read, append and update rows", "table",
          "#0f9d58", cat="Integrations"),
    _core("google_calendar", "Google Calendar", "Create, update and delete events", "clock",
          "#4285f4", cat="Integrations"),
    _core("google_drive", "Google Drive", "Upload, download and search files", "folder",
          "#fbbc04", cat="Integrations"),
    _core("whatsapp", "WhatsApp", "Send WhatsApp messages", "chat", "#25d366",
          cat="Integrations"),
    _core("telegram", "Telegram", "Send Telegram messages with a bot", "send", "#229ed9",
          cat="Integrations"),
    _core("postgresql", "PostgreSQL", "Query, insert and update rows", "database",
          "#336791", cat="Integrations"),
    _core("mysql", "MySQL", "Query, insert and update rows", "database", "#00758f",
          cat="Integrations"),
    _core("rest_api", "REST API", "GET, POST, PUT and DELETE on any HTTP API", "globe",
          "#34d399", cat="Integrations"),
    _core("airtel_money", "Airtel Money", "Collect and send money", "card", "#e40000",
          cat="Integrations"),
    _core("tnm_mpamba", "TNM Mpamba", "Collect and send money", "card", "#0f9d58",
          cat="Integrations"),
]


CATALOG = {i.key: i for i in _ITEMS}
CATEGORIES = ["Triggers", "Actions", "Logic", "Data transformation", "AI"]
# Groups that only exist once something is installed or added; the workflow
# picker shows them after the built-in categories.
DYNAMIC_CATEGORIES = ["Integrations", "Custom"]

# No online plugins ship with the app: every integration is added by the person as a custom one.
ONLINE_PLUGINS: list[OnlinePlugin] = []
