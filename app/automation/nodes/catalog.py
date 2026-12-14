"""Metadata for the Phase 2 node kinds: fields, inputs, outputs and help.

One record describes one node kind. The engine runs the node class with the same
``type``; the settings panel builds its form from ``fields``; the docs are made from
the same record, so the description can never drift from the code.

Adding a node means adding one record here and one small class in its category
folder. No change to the engine or to the panel is needed.

Plain Python, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Field:
    """One setting in a node's configuration panel."""

    name: str
    kind: str = "text"          # text | textarea | number | boolean | select | rows
    label: str = ""
    help: str = ""
    default: Any = ""
    options: tuple = ()         # select: ((label, value), ...)
    columns: tuple = ()         # rows: ((key, kind, placeholder, options, width), ...)


@dataclass(frozen=True)
class NodeSpec:
    """Everything a person and the UI need to know about a node kind."""

    type: str
    title: str
    category: str               # trigger | action | logic | data | ai
    description: str
    inputs: tuple = ("data",)
    outputs: tuple = ("data",)
    ports: tuple = ("",)        # labels of the outgoing connections on the canvas
    fields: tuple = ()
    docs: str = ""


def _f(name, kind="text", label="", help="", default="", options=(), columns=()):
    return Field(name, kind, label or name.replace("_", " ").title(), help, default,
                 options, columns)


def _rows(name, label, columns, help=""):
    return Field(name, "rows", label, help, (), (), tuple(columns))


_OPERATORS = ("equals", "not equals", "contains", "does not contain", "starts with",
              "ends with", "greater than", "less than", "is empty", "is not empty",
              "is true", "is false")
_FIELD_TYPES = ("text", "number", "boolean", "json")


NODE_SPECS: dict[str, NodeSpec] = {s.type: s for s in (
    # ---------------------------------------------------------------- triggers
    NodeSpec(
        "email_trigger", "Email trigger", "trigger",
        "Start a workflow when the project mailbox receives mail.",
        outputs=("mail",),
        fields=(
            _f("folder", label="Mailbox folder", default="INBOX"),
            _f("from_contains", label="From contains",
               help="Only mail whose sender address holds this text. Empty means any sender."),
            _f("subject_contains", label="Subject contains",
               help="Only mail whose subject holds this text. Empty means any subject."),
            _f("has_attachment", "boolean", "Only mail with an attachment", default=False),
            _f("unread_only", "boolean", "Only unread mail", default=True),
            _f("mark_read", "boolean", "Mark the messages as read", default=True),
            _f("limit", "number", "How many messages to read", default=10),
            _f("save_as", label="Save the messages as", default="mail"),
        ),
        docs="An active workflow listens to the project mailbox (Settings → Channels) and "
             "starts when new mail arrives. Filter by sender, subject or attachment. The "
             "message is {{mail}} in a later step. A message is used once: the Message-ID "
             "is saved, so a second read never starts a second run.",
    ),
    NodeSpec(
        "db_event", "Database event trigger", "trigger",
        "Start a workflow from rows in a local SQLite database.",
        outputs=("rows",),
        fields=(
            _f("database", label="Database file", default="data/officemind.db",
               help="A file inside the project, for example data/officemind.db, or a "
                    "postgresql:// or mysql:// address."),
            _f("table", label="Table to watch",
               help="Rows from this table start the workflow. Leave empty to watch a query."),
            _f("event", "select", "Start when",
               options=(("a new row appears", "New row"),
                        ("a row changes", "Updated row"),
                        ("a row is new or changed", "New or updated row"),
                        ("a row is deleted", "Deleted row"),
                        ("a watched column changes", "Column changes")),
               default="New row"),
            _f("key_column", label="Key column", default="id",
               help="The column that identifies one row, usually id."),
            _f("watch_column", label="Changed-time column",
               help="For 'Updated row', the column that changes, for example updated_at."),
            _f("where", "textarea", "Only rows that match",
               help="An optional SQL condition, for example status = 'pending'."),
            _f("poll_seconds", "number", "Check every (seconds)", default=30),
            _f("query", "textarea", "Query (when no table is set)",
               help="A SELECT query. The first read only remembers the rows.",
               default="SELECT * FROM changes ORDER BY id DESC LIMIT 100"),
            _f("limit", "number", "Maximum rows", default=100),
            _f("save_as", label="Save the rows as", default="rows"),
        ),
        docs="Watches a table with a saved cursor, so a row is used once and a restart "
             "never repeats old work. The row arrives as {{row}}, and all rows of the "
             "event as {{rows}}. SQLite needs no extra setup; PostgreSQL and MySQL need "
             "their driver installed.",
    ),
    NodeSpec(
        "file_event", "File trigger", "trigger",
        "Start a workflow when a file arrives in a folder.",
        outputs=("file",),
        fields=(
            _f("folder", label="Folder to watch", default="documents",
               help="A folder inside the project, or a full path."),
            _f("pattern", label="File pattern", default="*",
               help="For example *.pdf or invoice-*.docx."),
            _f("events", "select", "Start when",
               options=(("a new file appears", "New file"),
                        ("a file changes", "Changed file"),
                        ("a file is new or changes", "New or changed file"),
                        ("a file is deleted", "Deleted file")),
               default="New file"),
            _f("poll_seconds", "number", "Check every (seconds)", default=15),
            _f("save_as", label="Save the file as", default="file"),
        ),
        docs="Watches a folder while the workflow is active. A new file arrives as "
             "{{file}} (its full path) and {{files}} (a list). The first check only "
             "remembers what is already there, so old files start nothing.",
    ),

    # ------------------------------------------------------------------- logic
    NodeSpec(
        "switch", "Switch", "logic",
        "Send each item down one of three routes by its value.",
        outputs=("case 1", "case 2", "else"), ports=("case 1", "case 2", "else"),
        fields=(
            _f("value", label="Value", help="Use {{field}} to compare a value from an earlier step.",
               default="{{status}}"),
            _rows("cases", "Cases",
                  (("value", "text", "value to match", None, 1),
                   ("label", "text", "name (optional)", None, 1))),
        ),
        docs="Compares the value with the first case, then the second case. The item "
             "leaves by 'case 1', 'case 2' or 'else'. Use If/Else when two routes are "
             "enough.",
    ),
    NodeSpec(
        "merge", "Merge", "logic",
        "Join branches that ran before this step into one list or one object.",
        fields=(
            _f("mode", "select", "Combine",
               options=(("Append lists", "Append lists"), ("Merge fields", "Merge fields"),
                        ("Keep first non-empty", "Keep first")),
               default="Append lists"),
            _f("source", label="Source (optional)", help="Leave empty to use every list in the input."),
            _f("save_as", label="Save the result as", default="items"),
        ),
        docs="The engine waits for every branch that feeds this step. Append lists "
             "puts all items in one list. Merge fields combines objects; a later value "
             "wins on the same key.",
    ),
    NodeSpec(
        "filter", "Filter", "logic",
        "Keep only the items that match your conditions.",
        fields=(
            _f("source", label="Items", help="A list from an earlier step, for example {{rows}}.",
               default="{{items}}"),
            _f("combine", "select", "Match",
               options=(("All conditions must match (AND)", "AND"),
                        ("Any condition can match (OR)", "OR")),
               default="AND"),
            _rows("rules", "Conditions",
                  (("left", "text", "{{item.amount}}", None, 3),
                   ("op", "combo", "", _OPERATORS, 3),
                   ("right", "text", "value", None, 2))),
        ),
        docs="Checks each item from the source list against the conditions. Matching "
             "items are saved as {{items}}; the rest are dropped. A missing list gives "
             "an error, so the step says what it needs.",
    ),
    NodeSpec(
        "loop", "Loop / Iterate", "logic",
        "Run the steps after this node once for every item in a list.",
        outputs=("each item", "done"), ports=("each item", "done"),
        fields=(
            _f("source", label="Items", default="{{items}}"),
            _f("item_name", label="Name of one item", default="item"),
            _rows("operations", "Changes for each item (optional)",
                  (("field", "text", "field name", None, 1),
                   ("value", "text", "{{item.name}}", None, 2)),
                  "Use {{item.field}} to read the current item."),
            _f("limit", "number", "Maximum items", default=1000),
            _f("save_as", label="Save the results as", default="items"),
        ),
        docs="Runs the steps after this node once for every item in the list. Each "
             "item is {{item}}, so one email step sends one email per item. Connect "
             "the steps to the 'each item' port. The 'done' port runs once after every "
             "item, with the list of results in {{results}}. The limit stops a very "
             "large list.",
    ),
    NodeSpec(
        "wait", "Wait / Delay", "logic",
        "Pause the workflow for a number of seconds, or until a date and time.",
        fields=(
            _f("seconds", "number", "Seconds to wait", default=5),
            _f("until", label="Or wait until (optional)",
               help="An ISO date and time, for example 2026-12-31T09:00."),
            _f("reason", label="Reason (optional)", help="Shown in the run log."),
        ),
        docs="Pauses the run. 'Wait until' takes a date and time and waits for it; "
             "leave it empty to use the number of seconds. A test run does not wait; "
             "it only reports the delay. The longest wait is 300 seconds, or one day "
             "for 'wait until'.",
    ),
    NodeSpec(
        "sub_workflow", "Sub-workflow", "logic",
        "Run another workflow as one step of this workflow.",
        fields=(
            _f("flow_id", label="Workflow",
               help="The name, id or file name of another workflow in this project."),
            _f("save_as", label="Save the result as", default="result"),
        ),
        docs="Runs another workflow with the data of this run as its input. The child "
             "workflow's run record comes back as {{result}}. A child can call another "
             "child, up to five levels deep.",
    ),
    NodeSpec(
        "compare", "Compare", "logic",
        "Compare two values and save the answer.",
        fields=(
            _f("left", label="First value", default="{{amount}}"),
            _f("op", "select", "Condition", options=tuple((o, o) for o in _OPERATORS),
               default="equals"),
            _f("right", label="Second value"),
            _f("save_as", label="Save the answer as", default="comparison"),
        ),
        docs="Compares two values with the same operators as If/Else. The answer is "
             "true or false, saved as {{comparison}}. The step never stops the run.",
    ),
    NodeSpec(
        "stop", "Stop workflow", "logic",
        "End the run here with success or with an error.",
        fields=(
            _f("status", "select", "End the run as",
               options=(("Success", "success"), ("Error", "error")), default="success"),
            _f("message", "textarea", "Message for the run log"),
        ),
        docs="Ends the whole run at this step. Choose Error when the workflow must "
             "report a failure, for example after a check that did not pass.",
    ),
    NodeSpec(
        "error_handler", "Error handling", "logic",
        "Set safe fallback values when an earlier step failed.",
        fields=(
            _f("message", "textarea", "Note for the run log"),
            _rows("fallback", "Fallback values",
                  (("name", "text", "field name", None, 1),
                   ("value", "text", "fallback value", None, 2))),
        ),
        docs="Gives later steps a value to use when an earlier step failed. Set that "
             "earlier step to 'Continue with fallback' in its Error handling section. "
             "With the default 'Stop the workflow', the run stops before this step.",
    ),

    # ---------------------------------------------------------------- data
    NodeSpec(
        "set_variables", "Set variables", "data",
        "Create named values for later steps.",
        fields=(
            _rows("variables", "Variables",
                  (("name", "text", "name", None, 1),
                   ("value", "text", "value or {{field}}", None, 2))),
        ),
        docs="Makes named values, for example total = {{amount}}. Text is rendered, "
             "so {{field}} inserts data from an earlier step. JSON, numbers and true/"
             "false keep their type.",
    ),
    NodeSpec(
        "edit_fields", "Edit fields", "data",
        "Change, add or remove fields in the incoming data.",
        fields=(
            _rows("fields", "Fields",
                  (("name", "text", "field name", None, 1),
                   ("type", "combo", "", _FIELD_TYPES, 1),
                   ("value", "text", "value or {{field}}", None, 2)),
                  "Set a field to an empty value to clear it."),
        ),
        docs="Writes each field into the run data. Choose the type so a number stays "
             "a number. An empty value removes the field.",
    ),
    NodeSpec(
        "map_data", "Map data", "data",
        "Rename fields or build new objects from a list.",
        fields=(
            _f("source", label="Items", default="{{items}}"),
            _rows("mapping", "Field map",
                  (("from", "text", "old field", None, 1),
                   ("to", "text", "new field", None, 1))),
            _f("keep_others", "boolean", "Keep fields that are not in the map", default=False),
            _f("save_as", label="Save the result as", default="mapped"),
        ),
        docs="Reads each item in the source list and copies the named fields to their "
             "new names. Old names are dropped unless you keep the other fields. One "
             "object in gives one object out.",
    ),
    NodeSpec(
        "convert_json", "Convert JSON", "data",
        "Turn JSON text into data, or data into JSON text.",
        fields=(
            _f("source", label="Value", default="{{response}}"),
            _f("mode", "select", "Convert",
               options=(("JSON text to data", "parse"), ("Data to JSON text", "dump")),
               default="parse"),
            _f("pretty", "boolean", "Pretty text", default=True),
            _f("save_as", label="Save the result as", default="data"),
        ),
        docs="Use 'JSON text to data' after an HTTP step that returns text. Use 'Data "
             "to JSON text' before a step that needs a JSON string. Bad JSON gives a "
             "clear error with the position of the problem.",
    ),
    NodeSpec(
        "aggregate", "Aggregate", "data",
        "Count, sum or collect the values of a list.",
        fields=(
            _f("source", label="Items", default="{{items}}"),
            _f("operation", "select", "Operation",
               options=tuple((o, o) for o in ("Count", "Sum", "Average", "Minimum",
                                              "Maximum", "Collect", "Unique", "Join")),
               default="Count"),
            _f("field", label="Field (when needed)", help="A field of each item, for example amount."),
            _f("separator", label="Separator for Join", default=", "),
            _f("save_as", label="Save the result as", default="summary"),
        ),
        docs="Gives one answer for a whole list: a count, a sum, an average, the "
             "smallest or largest value, a list of one field, the distinct values, or "
             "one joined text. The answer is saved as {{summary}}.",
    ),
    NodeSpec(
        "split_data", "Split data", "data",
        "Split a list or text into smaller parts.",
        fields=(
            _f("source", label="Value", default="{{items}}"),
            _f("mode", "select", "Split",
               options=(("Into chunks", "chunks"), ("Text by separator", "separator"),
                        ("List by field", "field")),
               default="chunks"),
            _f("size", "number", "Items in each chunk", default=10),
            _f("separator", label="Separator", default=","),
            _f("field", label="Field to group by"),
            _f("save_as", label="Save the parts as", default="items"),
        ),
        docs="Cuts a long list into chunks, splits text into lines or values, or "
             "groups list items by the value of one field. The parts are saved as a "
             "list in {{items}}.",
    ),
    NodeSpec(
        "date_time", "Date and time", "data",
        "Format, add to or compare dates and times.",
        fields=(
            _f("source", label="Date or time", default="{{today}}",
               help="An ISO date, for example 2026-12-11, or {{field}}."),
            _f("mode", "select", "Action",
               options=(("Format a date", "format"), ("Now", "now"),
                        ("Add time", "add"), ("Difference", "difference"),
                        ("One part", "part")),
               default="format"),
            _f("format", label="Output format", default="%Y-%m-%d",
               help="Python formats: %Y year, %m month, %d day, %H hour, %M minute."),
            _f("amount", "number", "Amount to add", default=0),
            _f("unit", "select", "Unit",
               options=(("Days", "days"), ("Hours", "hours"),
                        ("Minutes", "minutes"), ("Seconds", "seconds")),
               default="days"),
            _f("part", "select", "Part to take",
               options=(("Year", "year"), ("Month", "month"), ("Day", "day"),
                        ("Hour", "hour"), ("Minute", "minute"), ("Weekday", "weekday")),
               default="day"),
            _f("other", label="Second date (for Difference)",
               help="Leave empty to compare with now."),
            _f("save_as", label="Save the result as", default="date"),
        ),
        docs="Reads an ISO date or time. Format gives text in your pattern. Add time "
             "moves a date forward or back. Difference gives a number of days, hours, "
             "minutes or seconds. One part gives the year, month, day, hour, minute or "
             "weekday. The result is saved as {{date}} with text and ISO values.",
    ),
    NodeSpec(
        "text", "Text processing", "data",
        "Clean, change or pick parts of text.",
        fields=(
            _f("source", label="Text", default="{{text}}"),
            _f("mode", "select", "Action",
               options=tuple((o, o) for o in ("Uppercase", "Lowercase", "Trim", "Replace",
                                              "Extract with pattern", "Split", "Join",
                                              "Length", "Slug")),
               default="Trim"),
            _f("find", label="Find"),
            _f("replace", label="Replace with"),
            _f("pattern", label="Pattern", help="A regular expression for 'Extract with pattern'."),
            _f("separator", label="Separator", default=","),
            _f("save_as", label="Save the result as", default="text"),
        ),
        docs="Plain text work without code: change case, trim spaces, replace words, "
             "extract a match with a regular expression, split and join, count "
             "characters, or make a web-safe slug. The result is saved as {{text}}.",
    ),

    # ------------------------------------------------------------------- AI
    NodeSpec(
        "ai_generate", "AI text generation", "ai",
        "Write text with an AI provider.",
        fields=(
            _f("provider_id", label="AI provider", help="Empty uses the first provider you added."),
            _f("prompt", "textarea", "Prompt", default="Write a short reply to {{message}}."),
            _f("system", "textarea", "System instruction (optional)"),
            _f("save_as", label="Save the answer as", default="answer"),
        ),
        docs="Sends the prompt to the AI provider you added under Integrations. The "
             "answer is text, saved as {{answer}}. A test run does not call the AI.",
    ),
    NodeSpec(
        "ai_extract", "Information extraction", "ai",
        "Read named values from text.",
        fields=(
            _f("provider_id", label="AI provider"),
            _f("text", "textarea", "Text to read", default="{{message}}"),
            _f("fields", label="Fields to find", default="name, amount, date",
               help="Separate the field names with commas."),
            _f("save_as", label="Save the values as", default="extracted"),
        ),
        docs="Asks the AI to answer only with a JSON object that has your field names. "
             "The node checks the answer and gives a clear error when the AI does not "
             "return JSON. The values are saved as {{extracted}}.",
    ),
    NodeSpec(
        "ai_classify", "Classification", "ai",
        "Choose one category for a text.",
        fields=(
            _f("provider_id", label="AI provider"),
            _f("text", "textarea", "Text to classify", default="{{message}}"),
            _f("categories", label="Categories", default="urgent, normal, spam",
               help="Separate the categories with commas."),
            _f("save_as", label="Save the category as", default="classification"),
        ),
        docs="Asks the AI to pick exactly one of your categories. The answer is checked "
             "against the list. The category is saved as {{classification}}.",
    ),
    NodeSpec(
        "ai_summarize", "Summarization", "ai",
        "Make a short summary of a text or a list of items.",
        fields=(
            _f("provider_id", label="AI provider"),
            _f("text", "textarea", "Text to summarize", default="{{text}}"),
            _f("length", "select", "Length",
               options=(("Short", "short"), ("Medium", "medium"), ("Detailed", "detailed")),
               default="medium"),
            _f("save_as", label="Save the summary as", default="summary"),
        ),
        docs="Sends the text to the AI provider with a length instruction. The summary "
             "is plain text, saved as {{summary}}. A test run does not call the AI.",
    ),
)}


def spec_for(key: str) -> NodeSpec | None:
    """The record for a node kind, or ``None`` when this kind has no record."""
    return NODE_SPECS.get(str(key))


def defaults_for(key: str) -> dict:
    """The default settings of a node kind."""
    spec = spec_for(key)
    if spec is None:
        return {}
    out = {}
    for item in spec.fields:
        value = item.default
        if isinstance(value, (list, dict)):
            value = type(value)(value)
        out[item.name] = value
        if item.kind == "rows":
            out[item.name] = list(value or [])
    return out


def categories() -> dict[str, str]:
    """The display name of each node category."""
    return {"trigger": "Triggers", "action": "Actions", "logic": "Logic",
            "data": "Data transformation", "ai": "AI"}
