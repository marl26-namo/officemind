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


def _app(key, name, cat, desc, color, mono=None, connected=False, trigger=False):
    return Integration(key, name, cat, desc, color, mono or name[0],
                       connected=connected, trigger=trigger)


def _core(key, name, desc, glyph, color, trigger=False, outputs=("",)):
    return Integration(key, name, "Core", desc, color, "", glyph, True, trigger, outputs)


_ITEMS = [
    # --- core nodes -------------------------------------------------------
    _core("manual", "Manual trigger", "Run the flow with a button click", "play", "#ff6d5a", True),
    _core("schedule", "Schedule", "Run every day, hour or custom interval", "clock", "#a78bfa", True),
    _core("webhook", "Webhook", "Run when an HTTP request arrives", "link", "#60a5fa", True),
    _core("http", "HTTP Request", "Call any REST API", "globe", "#34d399"),
    _core("code", "Code", "Transform data with Python or JavaScript", "code", "#fbbf24"),
    _core("if", "If", "Route items down true / false branches", "branch", "#34d399", outputs=("true", "false")),
    _core("ai_agent", "AI Agent", "Let an AI plan and use tools to finish a task", "bot", "#ff6d5a"),
    _core("approval", "Wait for approval", "Pause until a person approves", "check", "#fbbf24"),
    # --- Microsoft Office -------------------------------------------------
    _app("word", "Word", "Microsoft", "Create and fill Word documents", "#2b579a", "W"),
    _app("excel", "Excel", "Microsoft", "Read and write workbooks and tables", "#217346", "X"),
    _app("powerpoint", "PowerPoint", "Microsoft", "Generate slide decks from data", "#c43e1c", "P"),
    _app("outlook", "Outlook", "Microsoft", "Send, read and sort mail and calendar", "#0078d4", "O", True, True),
    _app("teams", "Microsoft Teams", "Microsoft", "Post messages and approval cards", "#5b5fc7", "T", True),
    _app("onedrive", "OneDrive", "Microsoft", "Store and share files", "#0a64c9", "O"),
    _app("sharepoint", "SharePoint", "Microsoft", "Lists, libraries and sites", "#038387", "S"),
    # --- Google Workspace -------------------------------------------------
    _app("gmail", "Gmail", "Google", "Trigger on mail, send and label messages", "#ea4335", "M", True, True),
    _app("gdrive", "Google Drive", "Google", "Upload, move and share files", "#1fa463", "D", True),
    _app("gdocs", "Google Docs", "Google", "Create and edit documents", "#4285f4", "D"),
    _app("gsheets", "Google Sheets", "Google", "Append rows and read ranges", "#0f9d58", "S", True),
    _app("gcalendar", "Google Calendar", "Google", "Create events and read availability", "#3b82f6", "C"),
    # --- Adobe ------------------------------------------------------------
    _app("acrobat", "Adobe Acrobat", "Adobe", "Merge, split, OCR and protect PDFs", "#e1251b", "A"),
    _app("adobesign", "Adobe Sign", "Adobe", "Send documents for e-signature", "#fa0f00", "S"),
    _app("photoshop", "Photoshop", "Adobe", "Batch edit and export images", "#1f9bf0", "Ps"),
    _app("illustrator", "Illustrator", "Adobe", "Create and export vector artwork", "#ff9a00", "Ai"),
    _app("express", "Adobe Express", "Adobe", "Generate branded graphics from templates", "#e04ad0", "E"),
    _app("coreldraw", "CorelDRAW", "Design", "Automate vector design and page exports", "#16a34a", "C"),
    # --- Messaging --------------------------------------------------------
    _app("whatsapp", "WhatsApp", "Messaging", "Send templates and replies to customers", "#25d366", "W", True, True),
    _app("sms", "SMS Gateway", "Messaging", "Send and receive text messages", "#6366f1", "S"),
    _app("slack", "Slack", "Messaging", "Post to channels and DM people", "#4a154b", "S", True),
    _app("telegram", "Telegram", "Messaging", "Bots, channels and alerts", "#2aabee", "T"),
    # --- Accounting -------------------------------------------------------
    _app("quickbooks", "QuickBooks", "Accounting", "Bills, invoices and ledgers", "#2ca01c", "Q", True),
    _app("xero", "Xero", "Accounting", "Sync contacts, invoices and payments", "#13b5ea", "X"),
    _app("zohobooks", "Zoho Books", "Accounting", "Online accounting and expenses", "#e42527", "Z"),
    _app("sage", "Sage", "Accounting", "Accounting for growing businesses", "#00a651", "S"),
    # --- Banking & payments ----------------------------------------------
    _app("stripe", "Stripe", "Banking", "Payments, payouts and subscriptions", "#635bff", "S"),
    _app("plaid", "Plaid", "Banking", "Bank account data and balances", "#0a85ea", "P"),
    _app("openbanking", "Open Banking", "Banking", "Statements and transfers over open APIs", "#0f766e", "OB"),
    _app("mobilemoney", "Mobile Money", "Banking", "Collect and send mobile wallet payments", "#d97706", "M"),
    # --- Government -------------------------------------------------------
    _app("taxportal", "Tax e-Filing", "Government", "File returns and read tax notices", "#334155", "T"),
    _app("registry", "Company Registry", "Government", "Look up and update company records", "#7c3aed", "R"),
    _app("eprocure", "e-Procurement", "Government", "Find and respond to public tenders", "#0e7490", "P"),
    _app("idverify", "ID Verification", "Government", "Verify national ID and licences", "#be123c", "ID"),
    # --- AI ---------------------------------------------------------------
    _app("claude", "Claude", "AI", "Chat, vision and document understanding", "#d97757", "C"),
    _app("openai", "OpenAI", "AI", "Chat, embeddings and speech models", "#10a37f", "O"),
    _app("groq", "Groq", "AI", "Fast hosted inference for open models", "#f55036", "G"),
    _app("gemini", "Google Gemini", "AI", "Google Gemini models for text and multimodal tasks", "#4285f4", "G"),
    _app("localllm", "Local model", "AI", "Run private models on your own machine", "#475569", "L"),
]

CATALOG = {i.key: i for i in _ITEMS}
CATEGORIES = ["Core", "Microsoft", "Google", "Adobe", "Design", "Messaging", "Accounting", "Banking", "Government", "AI"]
