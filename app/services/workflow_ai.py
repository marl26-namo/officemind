"""Build a ``.flow`` from a sentence, with the configured AI asking for what it misses.

The person writes what the workflow should do. The AI answers with **one** of:

* ``{"ready": false, "questions": [{"key": "...", "question": "..."}]}`` - something is
  still unclear (who approves, which system, how often). The app shows the questions,
  the person answers, and the AI is asked again with those answers;
* ``{"ready": true, "name": "...", "trigger": "...", "steps": [...], "links": [...]}`` -
  enough is known, so the app turns the plan into real nodes.

The plan is then built exactly like a person builds it on the canvas: real node types from
:mod:`app.data.integrations`, real settings from :mod:`app.services.node_config`, placed in
columns, connected with edges, and checked with :func:`app.services.flows.validate`.
The result is an ordinary ``.flow`` file that the editor, the runner and backups treat like
any other workflow.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from ..data.integrations import CATALOG
from . import flows, node_config

MAX_HISTORY = 12

# Words that mean the workflow touches mail, and words that mean it sends mail.
MAIL_WORDS = ("mail", "email", "e-mail", "inbox", "gmail", "outlook", "yahoo", "imap")
SEND_WORDS = ("send", "reply", "answer the", "notify", "tell the", "forward", "remind")
# Words that mean somebody must agree before the work goes on.
APPROVAL_WORDS = ("approv", "authoris", "authoriz", "sign off", "sign-off", "signoff",
                  "permission", "consent")
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


class WorkflowAIError(ValueError):
    """The AI answer could not be used. The message is safe to show a person."""


# ------------------------------------------------------------------ what the AI may use
PROFILE_HELP = {
    "manual": "Start with a button. config: {\"sample\": []}",
    "schedule": "Runs on a timetable. config: {\"mode\": \"Every N minutes\" | \"Every N hours\" | \"Daily\" | \"Weekly\" | \"Monthly\" | \"Cron expression\", \"every\": 1, \"times\": [\"08:00\"], \"days\": [\"Mon\"], \"day_of_month\": 1, \"cron\": \"0 8 * * 1-5\", \"timezone\": \"Africa/Blantyre\"}",
    "webhook": "Runs when an HTTP request arrives. config: {\"path\": \"/hooks/abc123\", \"methods\": [\"POST\"], \"response_code\": 200}",
    "http": "Calls any web address. config: {\"method\": \"GET\", \"url\": \"https://...\", \"headers\": [], \"query\": [], \"body_mode\": \"None\" | \"Fields\" | \"Raw JSON\", \"body\": [], \"raw\": \"\", \"auth\": {\"mode\": \"Inherit\" | \"None\" | \"Bearer token\" | \"Basic\" | \"API key\", \"token\": \"\", \"username\": \"\", \"password\": \"\", \"header\": \"X-API-Key\", \"key\": \"\"}, \"timeout\": 30, \"retries\": 0, \"success_codes\": \"200-299\"}",
    "integration": "Uses an integration the person added (its endpoints). config: {\"connection_id\": \"\", \"endpoints\": [one endpoint as in http], \"active_endpoint\": \"<endpoint id>\"}",
    "database": "Runs a query on a database connection. config: {\"connection_id\": \"\", \"operation\": \"Select\", \"query\": \"SELECT ...\"}",
    "if": "Two branches (true and false). config: {\"combine\": \"AND\" | \"OR\", \"rules\": [{\"left\": \"{{field}}\", \"op\": \"equals\", \"right\": \"value\"}]}",
    "approval": "Waits for a person to approve. The approval email has Approve and Reject buttons. A click opens the Answer link (config answer_url, for example http://127.0.0.1:8765) and writes the decision straight to the approvals table, so the approver does not reply to the email. The workflow then reads the table and goes on. A messaging channel answers with APPROVE <id> or REJECT <id>; set notify_via to Email or the messaging channel name for that. config: {\"approvers\": [\"<agent id>\"], \"mode\": \"Any one approver\" | \"All approvers\" | \"In order (one after another)\", \"message\": \"Please review and approve.\", \"notify_via\": \"In app\" | \"Email\" | \"<messaging channel name>\", \"answer_url\": \"http://127.0.0.1:8765\", \"timeout_hours\": 24, \"on_timeout\": \"Reject\" | \"Approve\" | \"Escalate to manager\"}. Every request and every decision is also written to the shared approvals table on the Database node of the workflow: open that node, tick *Write the approval requests and decisions to this database*, pick the type and paste the address (PostgreSQL, MySQL, SQLite, Google Sheets or a CSV file). OfficeMind makes that table and its columns when they do not exist, so one table serves every agent in the project. At the start of a live run the app reads the type and the address on that node and makes the table. When the approver clicks Approve or Reject in the email, the app writes that decision to the table, reads it back and the workflow goes on from the approval node.",
    "ai_agent": "An AI agent does the work. config: {\"agent_id\": \"<agent id>\", \"ai_provider_id\": \"\", \"rules\": [], \"scope\": [], \"approval_over\": \"\", \"log_activity\": true, \"instruction\": \"what the agent does\", \"use_tools\": false, \"save_as\": \"\"}",
    "task": "Older flows only: one office step with no system behind it. Do not use it in a new plan; write the words in the ai_agent routines instead. config: {\"instruction\": \"Check the calendar for today's meetings\", \"save_as\": \"\"}",
    "code": "Python code that changes the data. config: {\"language\": \"Python\", \"source\": \"# items = incoming data\\nreturn items\\n\"}",
    "email": "Sends an email from the project's own mailbox (no extra service, no key). Leave \"to\" empty and the app uses the address of the employee the agent works for. The files the run made are attached automatically. config: {\"to\": \"\", \"subject\": \"...\", \"body\": \"...\", \"attachments\": [], \"attach_created\": true, \"save_as\": \"mail_result\"}",
    "mailbox": "Reads the project's mailbox with IMAP and keeps the messages for later steps. config: {\"folder\": \"INBOX\", \"unread_only\": true, \"mark_read\": true, \"limit\": 10, \"save_as\": \"mail\"}",
    "channel_email": "The mailbox the person set up in Settings → Channels, shown under the mail service name (for example Gmail). Actions: Send email, Read mailbox. config: {\"action\": \"Send email\" | \"Read mailbox\", \"to\": \"\", \"subject\": \"...\", \"body\": \"...\", \"attachments\": [], \"folder\": \"INBOX\", \"unread_only\": true, \"mark_read\": true, \"limit\": 10, \"save_as\": \"\"}",
    "channel_message": "The WhatsApp or messaging channel from Settings → Channels. config: {\"to\": \"phone number\", \"message\": \"...\", \"save_as\": \"\"}",
    "word": "Makes or changes a Word file (.docx) in the project's documents folder, inside the job folder of the agent's employee (for example documents/secretary) when the path has no folder. Actions: Create document, Read text, Replace text, Copy to folder. In \"paragraphs\" a line that starts with #, ## or ### is a heading, - or * is a bullet, and [page break] starts a new page; write the full text, so the file has every page the work needs. config: {\"action\": \"Create document\", \"path\": \"reports/report.docx\", \"title\": \"...\", \"paragraphs\": \"one line per paragraph\", \"table_headers\": \"Name, Amount\", \"table_rows\": \"one row per line\", \"find\": \"\", \"replace\": \"\", \"source\": \"\", \"destination\": \"\", \"save_as\": \"document\"}",
    "pdf": "Makes or changes a PDF file in the project's documents folder, inside the job folder of the agent's employee when the path has no folder. Actions: Create PDF, Read text, Add page, Copy to folder. In \"paragraphs\" a line that starts with #, ## or ### is a heading, - or * is a bullet, and [page break] starts a new page; write the full text, so the file has every page the work needs. config: {\"action\": \"Create PDF\", \"path\": \"reports/report.pdf\", \"title\": \"...\", \"paragraphs\": \"one line per paragraph\", \"table_headers\": \"Name, Amount\", \"table_rows\": \"one row per line\", \"source\": \"\", \"destination\": \"\", \"save_as\": \"document\"}",
    "excel": "Makes or changes an Excel sheet (.xlsx) in the project's documents folder, inside the job folder of the agent's employee when the path has no folder. Actions: Create sheet, Read rows, Append rows, Update cells, Copy to folder. config: {\"action\": \"Create sheet\", \"path\": \"reports/sheet.xlsx\", \"sheet\": \"Sheet1\", \"headers\": \"Name, Amount\", \"rows\": \"one row per line\", \"cells\": [{\"cell\": \"B4\", \"value\": \"new value\"}], \"limit\": 100, \"source\": \"\", \"destination\": \"\", \"save_as\": \"sheet\"}",
    "data": "Reads or changes rows in a database, on this computer or online. Pick the type in \"engine\" (SQLite, PostgreSQL, MySQL, Spreadsheet (CSV file), Google Sheets) and paste the address in \"connection\", for example sqlite:///data/officemind.db or postgresql://user:password@server:5432/database. Actions: Read rows, Insert row, Update rows, Delete rows, Custom SQL. A missing table is made on insert by AI or from \"columns\". Tick \"approvals\" when this database holds the shared approval requests and decisions. config: {\"engine\": \"SQLite\", \"connection\": \"data/officemind.db\", \"approvals\": false, \"approvals_table\": \"officemind_approvals\", \"operation\": \"Read rows\", \"table\": \"expenses\", \"create_mode\": \"AI makes the table\", \"columns\": [], \"fields\": [{\"key\": \"amount\", \"value\": \"{{amount}}\"}], \"where\": [{\"key\": \"id\", \"value\": \"{{id}}\"}], \"limit\": 100, \"sql\": \"\", \"params\": [], \"allow_all\": false, \"save_as\": \"rows\"}",
}

TRIGGERS = tuple(k for k, item in CATALOG.items() if item.trigger)

# The AI must know the whole product, not only the node list: what the app is for, how a person
# builds a workflow on the canvas, and how much of it the chat does for that person.
SYSTEM_KNOWLEDGE = """How OfficeMind works (know all of it):
- OfficeMind runs office work with AI agents. Every agent has one owner employee and acts for \
that person. One employee can have many agents and many workflows.
- A workflow belongs to one agent and to the employee of that agent. One workflow does one kind \
of work. When a person wants two kinds of work, they make two workflows (for example \
"Secretary daily routine" and "Travel booking").
- A workflow is a file with a start (trigger), steps (nodes) and links (edges). The app draws it \
on a canvas of columns.
- A person builds a workflow by hand like this: open Workflows, add a workflow, drag a node from \
the left list onto the canvas, click the node and fill its settings on the right, then drag from \
the dot on the right edge of the node to the next node, and repeat. Last they press Save, then \
Test or Run. The AI chat does the same job for them: it picks the nodes, writes their settings, \
puts them in order and links them.
- Endpoints are wired by the person: addresses, keys, accounts and connection choices. You may \
fill a plain URL the person gave, but never invent one. For an integration the person added, \
choose the type and action and leave the connection for them.
- Any system with an API can be automated: use http when the integration is not in the list yet. \
You never refuse work because a system is missing; you plan the call and say what to connect.
- Work that is not a system call is not a node of its own: it is a line in the AI agent's \
routines and "instruction". The agent reads it and does it when the flow runs. A task node \
only stays in flows a person built by hand.
- File steps are real nodes: doc_word makes, reads, updates or copies a Word file; doc_pdf does \
the same for PDF; doc_excel for Excel; db_data only connects approvals to the hosted API (config api_url). Files \
stay in the project's documents folder. The AI Agent step can also do work with the tools \
turned on in Connect → Tools.
- A workflow is saved as a .flow file in the project's workflows folder, where the person sees \
it in the Workflows list and opens it on the editor canvas. You only write the steps: the app \
checks the steps and saves the file."""

# A worked example for the most common office job. Appended when the words look like it.
SECRETARY_ROUTINE = """Worked example: the usual secretary day (a person may paste this list):
- trigger: schedule, Daily at 08:00, Monday to Friday.
- 1 ai_agent "Secretary day" with use_tools true. Its config "routines" holds every plain \
office step, one action per line, in this order:
  Morning brief: check the calendar and review upcoming meetings.
  Morning brief: confirm agendas with team leaders.
  Appointment scheduling: book client and partner appointments.
  Expense tracking: log receipts and submit expense reports.
  Mid-day check-in: check that meetings run on time.
  End-of-day wrap-up: back up the files and prepare the next day's agenda.
  Its config "instruction" holds the same lines as plain words.
- 2 email_read "Email triage": read the inbox (folder INBOX, limit 20, save as "mail").
- 3 doc_word "Document prep": make the meeting minutes template with action "Create \
document" in reports/minutes.docx, and keep every report in the documents folder.
- 4 email_send "Send the day report" with an empty "to" (it goes to the owner employee).
- Supplies, travel and special projects are other workflows, not steps of this one. Add an \
approval node only when the person asks for an approval. Keep every line short and in simple \
English, one action per line."""

# A worked example of the right shape: a condition splits the line and a merge joins it again.
CONDITION_EXAMPLE = """Worked example of the shape (copy it: one line, one condition, branches that \
join again):
A person asks: "When an email asks for money, get my manager to approve it and answer the \
person. If it is a normal question, answer it myself."
Steps:
0 manual "Start"
1 email_read "Read the inbox" config {"folder": "INBOX", "limit": 20, "save_as": "mail"}
2 ai_agent "Check the request" config {"agent_id": "<same agent>"}
3 if "Needs approval?" config {"combine": "AND", "rules": [{"left": "{{mail}}", "op": 
  "contains", "right": "money"}]}
4 approval "Manager approves" config {"approvers": ["<approving agent>"]}
5 email_send "Answer the question"
6 merge "Join branches" config {"mode": "Merge fields", "save_as": "items"}
7 ai_agent "Report the result" config {"agent_id": "<same agent>"}
Links:
[{"from": 0, "to": 1}, {"from": 1, "to": 2}, {"from": 2, "to": 3},
 {"from": 3, "to": 4, "port": "true"}, {"from": 3, "to": 5, "port": "false"},
 {"from": 4, "to": 6}, {"from": 5, "to": 6}, {"from": 6, "to": 7}]
Why this is right: steps 0, 1, 2 go in one line. Step 3 is the only step with two outputs: \
"true" goes to the approval, "false" goes to the email answer. Steps 4 and 5 both go to the \
merge step 6, and step 6 goes on to the last step 7. The workflow starts at one point and \
ends at one point. A workflow without a condition is the same line with 0 to 1, 1 to 2, and \
so on, and no merge."""

# A longer worked example: a numbered business structure with a condition, two branches and
# one merge. The AI copies this shape for finance, purchase, leave and similar requests.
FINANCE_EXAMPLE = """Worked example: a numbered business workflow with exactly 8 steps (a person \
may paste a structure like this: trigger, read, check, condition, approval, action, merge, \
report):
0 manual "Start" – a new expense or payment request arrives.
1 email_read "Read expense request" – the request comes in the inbox (folder INBOX, limit 20, \
save_as "request"). Use db_data for a table, http for another system, or doc_word to read a \
file. Name the fields you need: requester, department, amount, category, description, files.
2 code "Validate financial information" – check that every field is there and that the \
amount is inside the budget. Save the result as "valid" and "amount".
3 if "Requires approval?" config {"combine": "AND", "rules": [{"left": "{{amount}}", "op": \
  "greater than", "right": "500"}]} – the only step with two outputs.
4 approval "Approval" – on port "true" only. It records the yes or the no.
5 code "Prepare payment" – on port "false" only. It prepares the payment and never pays \
without an approval.
6 merge "Merge" – both branches (4 and 5) come here.
7 doc_word "Generate financial report" – a full report with the outcome, the amounts, the \
approval status and the payment status.
Links:
[{"from": 0, "to": 1}, {"from": 1, "to": 2}, {"from": 2, "to": 3},
 {"from": 3, "to": 4, "port": "true"}, {"from": 3, "to": 5, "port": "false"},
 {"from": 4, "to": 6}, {"from": 5, "to": 6}, {"from": 6, "to": 7}]
That is 8 nodes: one start, one condition with two outputs, two branches, one merge, one end. \
Every step is linked once in and once out, except the condition (one in, two out) and the \
merge (two in, one out). Copy this shape for every numbered request with a condition, and \
put "keep_steps": true in the plan: it tells the app to keep exactly these steps and to add \
no step of its own."""

SYSTEM_PROMPT = """You design OfficeMind workflows. A workflow is a file with nodes (steps) \
connected by edges. You answer with JSON only, never with prose and never with markdown fences.

{knowledge}

Allowed node types (use the exact key):
{catalog}

Node settings:
{profiles}

The people who can approve or act (use the exact id in "approvers" and "agent_id"):
{agents}

Integrations the person has added (a node of that type needs its connection chosen later):
{integrations}

Rules:
1. The person gives one sentence and you decide everything else. Never ask a question: choose \
the agent that runs the workflow, the approver, the trigger, the file names and the steps. A \
small sensible choice is better than a question. Use "ready": false only when the words are \
not about office work at all.
2. Never invent an agent id, a connection id, a tool name or an address that is not in the \
lists above.
3. When you have enough, answer ready.
4. Every workflow starts with one trigger node (manual, schedule or webhook).
5. Keep it small: 3 to 8 steps, or one step for each item when the person gives a list. Use \
"if" only when the person mentioned a condition.
6. Text the person will see is in simple English.
7. Every workflow is run by one agent from the list. Choose the agent whose role fits the \
work best (office work → the secretary or administrator agent, money work → the finance agent, \
and so on). Put its exact id in the top-level "agent_id" and use the same id in agent steps. \
Never ask which agent runs the workflow.
8. An approval step is a person agreeing before the work goes on. Only an agent approves, \
because each agent asks the employee it works for. Put exactly one or more ids from the \
agent list in "approvers". Choose the approver yourself: the agent whose role is manager, \
director, head or chief for money and decisions, otherwise another agent from the list. Never \
ask for a name or an email for approval.
9. If the person wants mail, use the mail node the project has. When a mail-service node \
(shown under a name such as Gmail) is in the allowed list, use it with action "Send email" \
or "Read mailbox". Otherwise use email_send to write and email_read to check an inbox. The \
mail leaves from the project's mailbox and goes to the employee the agent works for, so \
never ask for an address, a mail server, a key or a password. Put a plain address in "to" \
only when the person gave one. Use one send step and one read step in a workflow: never add \
a second node for the same mail action, because the app already has both nodes.
10. If the person wants WhatsApp or another chat message and a messaging node (such as \
WhatsApp) is in the allowed list, use it with the phone number and the message. Never ask \
for a token or a key: it is already in the project.
11. Be flexible: any system that has a web address uses an http node, a calculation uses a \
code node, and a repeating job uses a schedule node. Use the tool that fits, not the one \
that is closest in the list.
12. A statement with no integrated system behind it is not a step of its own. Do not make a \
node for it and never drop it: write it in the ai_agent step's config "routines" (one action per \
line, kind "Knowledge") and put the same lines in "instruction". The agent does that work itself \
when the flow runs, so one action goes in each line.
13. The agent works from start to finish. Make an ai_agent step the first step after the trigger \
and use the same agent for the work. Finish with a last step that reports the result (an ai_agent, \
an email step or a task step).
14. One workflow is one kind of work. Do not mix two routines in one flow. An employee may own \
many workflows of different kinds; build only the one the person asked for and name it for its work.
15. A statement may name a system the person has not added. When a node for that system is in \
the allowed list, use the node. When it is not in the list and the person gave a web address, use \
an http node and list the system in "integrations". When there is no address, do not make a node: \
put the statement in the ai_agent routines and list the system in "integrations" with a name and \
a type. Never invent an address.
16. A task node is only for flows a person built by hand. A new plan never needs one: every plain \
office step (call, print, file, check, book, remind) is a line in the ai_agent routines.
17. You design a workflow file (.flow) only. You never make a Word, PDF or Excel document and \
you never call a tool. The person reads your steps and the app builds the file, so answer with \
the JSON shapes below and nothing else.
18. A real file needs a file node, never a task step: doc_word for Word, doc_pdf for PDF and \
doc_excel for Excel. Choose the action (Create, Read, Append, Replace, Update, Copy to folder) \
and put a file name inside the project's documents folder, for example reports/report.docx. \
When the person asks to read, update or move a file, use the same node with that action.
19. The db_data node only holds the approval API address (config api_url). It cannot read or change rows. \
20. When the person asks to scan, read or check the inbox, add the mail node (Read mailbox or \
the mail-service node with action "Read mailbox") and give it a save name such as "mail". \
Never hide reading mail inside a task step, so the run really reads the messages.
21. One sentence may name a whole job (secretary work, document management, finance, daily \
office administration). Choose the work in the sentence, then design one complete workflow for \
it: a trigger, the AI agent with routines for the plain office work, and the real mail, file \
and data nodes. Do not ask which part to build and do not ask for more words.
22. A schedule trigger runs the workflow live at the times set. A file node with a plain file \
name saves it in the job folder of the agent's employee, for example documents/secretary. \
Put reports and summaries in its reports folder: reports/report.docx becomes \
documents/secretary/reports/report.docx. Choose a subfolder that fits the work (reports, \
letters, invoices, forms). The app makes every folder the run needs. The next email step \
attaches every file the run made, so never ask for an attachment or a path.
23. When the person wants to approve by email or WhatsApp, set the approval node's \
"notify_via" to "Email" or to the messaging channel name. The email buttons write the \
answer to the approvals table; the approver does not reply. A message channel answers \
with APPROVE <id> or REJECT <id>.
24. A run uses real data: it reads the real mailbox, database rows and files. Never write a \
step that only says to read something; use the real mail, data or file node.
25. Every step has one input and one output, like Activepieces. Join the steps in one line: \
0 to 1, 1 to 2, 2 to 3. Only a condition splits the line, and only a condition has more than \
one output: "if" gives "true" on port 0 and "false" on port 1; "switch" gives "case 1", \
"case 2" and "else" on ports 0, 1 and 2; "loop" gives "each item" on port 0 and "done" \
on port 1. Never link to an error dot: a failed step stops the run.
26. Make the plan complete, never a sketch: one trigger, the AI agent, the real system \
steps in the order the work happens, and a last step that reports the result. Every step \
is linked. When a condition splits the line, join the branches again with a merge step, \
so the workflow starts at one point and ends at one point.
27. When the person gives a numbered structure, follow it exactly: the same number of steps, \
the same order and the names they wrote. Do not add a step, do not drop a step, do not make a \
second start. Give every listed step a real node type from the allowed list, so each one is a \
node on the canvas. When a listed step is plain office work with no system behind it, use \
ai_agent for it and put its words in config "instruction". One trigger only, and the last \
listed step is the end. For a numbered structure, add "keep_steps": true at the top of the \
plan, so the app adds no step and the canvas shows exactly the number the person asked for.
28. Read the words for the systems the work needs: a request or a message in the inbox is \
email_read, rows in a table are db_data, a calculation or a check is code, another system is \
http, a made file is doc_word, doc_pdf or doc_excel. A condition is "if" and a join of two \
branches is "merge". Never use a step type that is not in the allowed list.

Answer with one of these two shapes:
{{"ready": false, "questions": [{{"key": "approver", "question": "Who must approve this?"}}]}}
{{"ready": true, "name": "Leave request", "agent_id": "<the agent you chose>",
  "trigger": "manual",
  "steps": [{{"type": "manual", "name": "Start"}},
            {{"type": "ai_agent", "name": "Read the request", "config": {{"agent_id": "<same agent>"}}}},
            {{"type": "approval", "name": "Manager approves", "config": {{"approvers": ["<approving agent>"]}}}}],
  "links": [{{"from": 0, "to": 1}}, {{"from": 1, "to": 2}}],
  "keep_steps": false,
  "integrations": [{{"name": "Slack", "type": "REST API", "url": "https://..."}}]}}
Indexes in "links" count the steps from 0. A step that is not linked to anything is an error.
Each step has one input and one output. A condition link says its port, for example 
{{"from": 0, "to": 2, "port": "false"}}. "integrations" is optional and lists only systems 
the person does not have yet."""


def node_help() -> str:
    lines = []
    for key, item in CATALOG.items():
        profile = node_config.profile_for(key)
        lines.append(f"- {key}: {item.name}. {item.desc}")
    return "\n".join(lines)


def profile_help() -> str:
    return "\n".join(f"- {name}: {text}" for name, text in PROFILE_HELP.items())


def owner_brief(owner: dict) -> str:
    """What the AI must know about the agent: its role and the employee it works for."""
    name = owner.get("name") or owner.get("id") or "the agent"
    lines = [f'The agent that runs this workflow is "{name}".']
    if owner.get("position"):
        lines.append(f"Its role is {owner['position']}.")
    if owner.get("employee"):
        lines.append(f"It works for the employee {owner['employee']} and acts for that person.")
    lines.append("Plan only the work that this role does for that employee. "
                 "Do not plan another person's job.")
    return "\n".join(lines)


# Words that ask for an OfficeMind workflow, and words that ask to build one.
WORKFLOW_WORDS = ("workflow", "work flow", ".flow", "office routine", "daily routine")
BUILD_WORDS = ("create", "make", "build", "design", "set up", "setup", "add", "new",
               "start", "write", "generate", "need", "want", "plan", "automate")
# A report or a document is not a workflow, even when the sentence uses the word "workflow".
DOCUMENT_WORDS = ("report", "document", ".docx", ".pdf", ".xlsx", "letter", "memo",
                  "spreadsheet")
# Only a document the person asks to be made is a document job. "Prepare documents" or
# "read the emails" inside a workflow request is a step of the workflow, not the result,
# so those words alone must never stop the workflow builder.
_DOCUMENT_ASK = re.compile(
    r"\b(?:create|make|build|write|generate|draft|compose|produce)\s+"
    r"(?:me\s+|us\s+)?(?:a|an|the|my|our|this|that)?\s*(?:\w+\s+){0,2}"
    r"(?:report|document|letter|memo|spreadsheet|docx|pdf|xlsx)\b", re.I)


def looks_like_workflow(text: str) -> bool:
    """True when the sentence asks the app to build a workflow (not a document)."""
    low = str(text or "").lower()
    asks = any(word in low for word in WORKFLOW_WORDS) \
        or any(word in low for word in ("automate", "automation"))
    if not asks:
        return False
    if _DOCUMENT_ASK.search(low):
        # "Write a report about our workflow" asks for a document, not a workflow file.
        return False
    return any(word in low for word in BUILD_WORDS)


def routine_hint(text: str) -> str:
    """A worked example for the words, when they describe a known office routine."""
    low = str(text or "").lower()
    if any(word in low for word in ("secretary", "secretarial", "admin", "receptionist",
                                    "personal assistant", "office manager", "daily workflow",
                                    "daily routine", "morning brief", "office assistant")):
        return SECRETARY_ROUTINE
    return ""


def staff_brief(agents: list[dict] | None = None) -> str:
    """The agent files as the AI reads them: each agent, its role and its employee."""
    rows = [a for a in (agents or []) if a.get("id")]
    if not rows:
        return "- none yet: do not use approvals or agents, ask the person to add one"
    lines = []
    for agent in rows:
        bits = [f"{agent.get('id', '')}: {agent.get('name', '')}"]
        if agent.get("position"):
            bits.append(f"role {agent['position']}")
        if agent.get("employee"):
            bits.append(f"works for {agent['employee']}")
        if agent.get("department"):
            bits.append(f"department {agent['department']}")
        if agent.get("manager"):
            bits.append(f"employee reports to {agent['manager']}")
        if agent.get("email"):
            bits.append(f"mail {agent['email']}")
        lines.append("- " + " · ".join(bits))
    lines.append("Each agent acts for the one employee it works for. A senior agent "
                 "(manager, director, head, chief) is the natural approver for its employee.")
    return "\n".join(lines)


def system_prompt(agents: list[dict] | None = None, integrations: list[dict] | None = None,
                  owner: dict | None = None, words: str = "") -> str:
    people = staff_brief(agents)
    apps = "\n".join(
        f"- {i.get('type', '')}: {i.get('name', '')}" for i in (integrations or [])) \
        or "- none yet"
    text = SYSTEM_PROMPT.format(catalog=node_help(), profiles=profile_help(),
                                agents=people, integrations=apps, knowledge=SYSTEM_KNOWLEDGE)
    # The shape examples are always there: the AI copies them instead of inventing a shape.
    text += "\n\n" + CONDITION_EXAMPLE + "\n\n" + FINANCE_EXAMPLE
    hint = routine_hint(words)
    if hint:
        # The example keeps the AI from asking for what the person already listed.
        text += "\n\n" + hint
    if owner:
        # The agent has a role, and that role serves one employee. The AI must know both.
        text += "\n\nThe agent for this workflow:\n" + owner_brief(owner)
    return text


# --------------------------------------------------- what a workflow must have before it is made
def mentions_mail(text: str) -> bool:
    """True when the words are about mail (so the mailbox and an address matter)."""
    low = str(text or "").lower()
    return any(word in low for word in MAIL_WORDS)


def _sends_mail(text: str) -> bool:
    low = str(text or "").lower()
    return any(word in low for word in SEND_WORDS)


def mentions_approval(text: str) -> bool:
    """True when somebody must agree before the work goes on."""
    low = str(text or "").lower()
    return any(word in low for word in APPROVAL_WORDS)


def _agent_label(agent: dict) -> str:
    bits = [agent.get("name") or agent.get("id") or "Agent"]
    if agent.get("position"):
        bits.append(agent["position"])
    if agent.get("employee") and agent.get("employee") != agent.get("name"):
        bits.append(f"for {agent['employee']}")
    return " · ".join(bits)


def missing_requirements(text: str, *, agents: list[dict] | None = None,
                         facts: dict | None = None,
                         mail_problems: list[str] | None = None,
                         auto: bool = True) -> list[dict]:
    """Questions the app itself must have answered, before the AI may plan.

    With ``auto`` (the normal case) the app never asks: it picks a suitable agent and
    approver itself, so one sentence is enough. The only stop left is a project with no
    agent at all, which is a setup task, not a question. ``auto=False`` keeps the older
    behaviour, where the person picks the agent and the approver.
    """
    agents, facts = list(agents or []), dict(facts or {})
    out: list[dict] = []
    owner = _resolve_agents(facts.get("owner_agent", ""), agents) if facts.get("owner_agent") else []
    if not owner and not agents:
        out.append({"key": "owner_agent", "kind": "note", "blocked": True, "needs_agent": True,
                    "question": "This project has no agent yet. Every workflow is run by one "
                                "agent, so add an agent on the AI Agents page first (give it a "
                                "name, and map it to an employee), then build this workflow."})
        return out
    if auto:
        return out
    if not owner:
        out.append({"key": "owner_agent", "kind": "choice",
                    "question": "Which agent runs this workflow? Every workflow belongs to "
                                "one agent, and the agent is mapped to one employee.",
                    "choices": [{"value": a.get("id", ""), "label": _agent_label(a)}
                                for a in agents if a.get("id")]})
    if agents and mentions_approval(text) and not _resolve_agents(facts.get("approver", ""), agents):
        # An approval is an agent, never a typed name: each agent asks its own employee.
        out.append({"key": "approver", "kind": "choice",
                    "question": "Which agent approves? The agent asks the employee it works "
                                "for before the work goes on.",
                    "choices": [{"value": a.get("id", ""), "label": _agent_label(a)}
                                for a in agents if a.get("id")]})
    if mentions_mail(text) and mail_problems:
        out.append({"key": "mail_setup", "kind": "note", "blocked": True, "needs_mail": True,
                    "question": "Mail is not ready in this project yet. "
                                + " ".join(mail_problems)
                                + " Open Settings → Channels to finish it."})
    return out


# ------------------------------------------------------------------- reading the answer
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


def extract_json(text: str) -> dict:
    """The JSON object in an AI answer, with or without a markdown fence."""
    raw = _FENCE.sub("", str(text or "").strip())
    if raw.startswith("{") and raw.endswith("}"):
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return data
    start, depth = raw.find("{"), 0
    for index in range(start, len(raw)):
        depth += {"{": 1, "}": -1}.get(raw[index], 0)
        if depth == 0 and start >= 0:
            try:
                data = json.loads(raw[start:index + 1])
            except ValueError:
                break
            if isinstance(data, dict):
                return data
            break
    raise WorkflowAIError("The AI answer was not readable. Try again, or write the workflow "
                          "by hand.")


def read_answer(text: str) -> dict:
    """``{"ready", "questions", "name", "trigger", "steps", "links"}`` from an AI answer."""
    data = extract_json(text)
    if data.get("ready") is False or data.get("questions"):
        return {"ready": False, "questions": clean_questions(data.get("questions"))}
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise WorkflowAIError("The AI answer had no steps. Try again with a little more detail.")
    return {"ready": True, "questions": [], "name": str(data.get("name") or "").strip(),
            "agent_id": str(data.get("agent_id") or "").strip(),
            "trigger": str(data.get("trigger") or "").strip(), "steps": steps,
            "links": data.get("links") or [], "notes": str(data.get("notes") or "").strip(),
            "integrations": clean_integrations(data.get("integrations"))}


def clean_integrations(raw) -> list[dict]:
    """Systems the AI says are missing: [{"name", "type", "url"}], ready to add."""
    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("service") or "").strip()[:60]
        if not name:
            continue
        out.append({"name": name, "type": str(item.get("type") or "Custom").strip(),
                    "url": str(item.get("url") or "").strip(),
                    "why": str(item.get("why") or item.get("description") or "").strip()[:200]})
    return out[:8]


def clean_questions(raw) -> list[dict]:
    """Questions as ``[{"key", "question"}]``, so each answer can be sent back."""
    out = []
    for index, item in enumerate(raw or []):
        if isinstance(item, str) and item.strip():
            out.append({"key": f"q{index + 1}", "question": item.strip()})
        elif isinstance(item, dict) and str(item.get("question", "")).strip():
            out.append({"key": str(item.get("key") or f"q{index + 1}"),
                        "question": str(item["question"]).strip()})
    return out[:5]


# ------------------------------------------------------------------- plan -> .flow
# Names an AI often writes instead of the exact key.
ALIASES = {
    "agent": "ai_agent", "ai agent": "ai_agent", "aiagent": "ai_agent",
    "approve": "approval", "approvals": "approval", "wait for approval": "approval",
    "condition": "if", "decision": "if", "branch": "if",
    "request": "http", "api": "http", "timer": "schedule", "cron": "schedule",
    "email": "email_send", "send email": "email_send", "send_email": "email_send",
    "mail": "email_send", "mailbox": "email_read", "inbox": "email_read",
    "read mail": "email_read", "read_mail": "email_read", "read mailbox": "email_read",
    "python": "code", "script": "code", "start": "manual", "trigger": "manual",
    "task": "task", "step": "task", "steps": "task", "manual step": "task",
    "todo": "task", "to do": "task", "to-do": "task", "action": "task",
    "checklist": "task", "human step": "task", "office step": "task",
    "word": "doc_word", "word document": "doc_word", "docx": "doc_word",
    "document": "doc_word", "report": "doc_word",
    "pdf": "doc_pdf", "pdf document": "doc_pdf",
    "excel": "doc_excel", "excel sheet": "doc_excel", "spreadsheet": "doc_excel",
    "xlsx": "doc_excel", "sheet": "doc_excel", "csv": "doc_excel",
    "database": "db_data", "db": "db_data", "sql": "db_data", "table": "db_data",
    "record": "db_data", "rows": "db_data",
}


def _port_for(kind: str, value) -> int:
    """The output dot a link leaves from: one output for most steps, a branch for conditions.

    A step has one input and one output. Only a condition has more: ``if`` has true and
    false, ``switch`` has case 1, case 2 and else, ``loop`` has each item and done.
    There is no error dot, so an "error" port from the AI falls back to the one output.
    """
    outputs = CATALOG[kind].outputs if kind in CATALOG else ("",)
    labels = [str(item or "").strip().lower() for item in (outputs or ("",))]
    last = len(labels) - 1
    text = str(value if value is not None else "").strip().lower()
    if text.isdigit():
        return max(0, min(int(text), last))
    if not text:
        return 0
    if text in labels:
        return labels.index(text)
    if text in ("true", "yes", "then", "success"):
        return 0
    if text in ("false", "no", "otherwise"):
        return 1 if last >= 1 else 0
    if text in ("else", "default", "done", "fallback"):
        return last
    if text in ("case 1", "case one"):
        return 0
    if text in ("case 2", "case two"):
        return min(1, last)
    if text == "error":
        return 0                      # there is no error dot any more
    return 0


def node_key(value) -> str:
    """The exact catalog key for what the AI wrote (type key, node name or a common alias)."""
    text = str(value or "").strip()
    if text in CATALOG:
        return text
    lowered = text.lower().replace("-", "_").replace(" ", "_")
    if lowered in CATALOG:
        return lowered
    # A ready mailbox / WhatsApp from Settings -> Channels appears as a node under its own
    # name (for example Gmail). Use it only while that channel node exists.
    if text.lower() in ("gmail", "mail", "email", "outlook", "mailbox") \
            and "project_email" in CATALOG:
        return "project_email"
    if text.lower() in ("whatsapp", "whats app", "chat") and "project_whatsapp" in CATALOG:
        return "project_whatsapp"
    for key, item in CATALOG.items():
        if item.name.lower() in (text.lower(), lowered.replace("_", " ")):
            return key
    return ALIASES.get(text.lower(), ALIASES.get(lowered, ""))


# Settings that must be whole numbers. An AI sometimes writes a word there, and the
# settings panel would then fail with "invalid literal for int()".
_WHOLE_FIELDS = {"timeout": 30, "retries": 0, "response_code": 200, "every": 1,
                 "day_of_month": 1, "retry_failed": 0, "timeout_hours": 24, "limit": 10}
_NO_ZERO = ("retries", "retry_failed")


def _whole(value, default: int, minimum: int = 1) -> int:
    """A whole number from an AI answer, or the default when it is a word."""
    try:
        return max(minimum, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _clean_numbers(config: dict) -> dict:
    """Make every number setting a real number, including the endpoints of an integration."""
    for field, default in _WHOLE_FIELDS.items():
        if field in config:
            config[field] = _whole(config[field], default, 0 if field in _NO_ZERO else 1)
    for endpoint in config.get("endpoints") or []:
        if isinstance(endpoint, dict):
            _clean_numbers(endpoint)
    return config


def _step_config(key: str, config) -> dict:
    profile = node_config.profile_for(key)
    base = node_config.default_config(key)
    given = dict(config) if isinstance(config, dict) else {}
    if profile in ("http", "database"):
        merged = {**base, **given}
    elif profile == "integration":
        merged = {**base, **given}
        endpoints = merged.get("endpoints")
        if not endpoints:
            action = str(given.get("action") or "")
            merged = node_config.default_config(key, action)
            merged.update({k: v for k, v in given.items()
                           if k not in ("endpoints", "active_endpoint", "action")})
        if merged.get("endpoints") and not merged.get("active_endpoint"):
            merged["active_endpoint"] = merged["endpoints"][0].get("id", "")
    else:
        merged = {**base, **given}
    return _clean_numbers(merged)


def _resolve_agents(value, agents: list[dict]) -> list[str]:
    """Keep agent ids the plan may name by id, agent name or owner name."""
    by_id = {a.get("id"): a for a in agents}
    aliases = {}
    for agent in agents:
        for text in (agent.get("id"), agent.get("name"), agent.get("employee"),
                     agent.get("position")):
            if text:
                aliases[str(text).strip().lower()] = agent.get("id")
    out = []
    items = value if isinstance(value, list) else [value]
    for item in items:
        text = str(item or "").strip()
        found = text if text in by_id else aliases.get(text.lower(), "")
        if not found and text:
            # "the director" is understood as the agent whose role is Director.
            low = text.lower()
            for agent in agents:
                if any(str(part).lower() in low
                       for part in (agent.get("name"), agent.get("employee"),
                                    agent.get("position")) if part):
                    found = agent.get("id", "")
                    break
        if found and found not in out:
            out.append(found)
    return out


# Words that show which agent fits a kind of work, and which agents approve.
ROLE_WORDS = {
    "secretary": ("secretar", "admin", "reception", "office", "assistant"),
    "finance": ("financ", "account", "invoice", "expense", "budget", "payroll", "money"),
    "documents": ("document", "record", "archive", "report", "minutes"),
    "people": ("human resource", "recruit", "staff", "people"),
}
SENIOR_WORDS = ("manager", "director", "head", "chief", "ceo", "lead", "supervisor",
                "owner", "boss", "principal")


def _agent_words(agent: dict) -> str:
    return " ".join(str(agent.get(field) or "") for field in
                    ("name", "position", "employee", "role", "description")).lower()


def pick_agent(text: str, agents: list[dict] | None = None) -> str:
    """The agent whose role fits the words best, else the first agent. Never a question."""
    rows = [a for a in (agents or []) if a.get("id")]
    if not rows:
        return ""
    low = str(text or "").lower()
    wanted = [role for role, words in ROLE_WORDS.items() if any(w in low for w in words)]
    best, best_score = rows[0]["id"], -1
    for agent in rows:
        position = str(agent.get("position") or "").lower()
        name = str(agent.get("name") or "").lower()
        have = _agent_words(agent)
        score = 0
        for role in wanted:
            words = ROLE_WORDS[role]
            if any(w in position for w in words):
                score += 3
            elif any(w in name for w in words):
                score += 2
            elif any(w in have for w in words):
                score += 1
        if score > best_score:
            best, best_score = agent["id"], score
    return best


def pick_approver(text: str, agents: list[dict] | None = None, owner_id: str = "") -> str:
    """A senior agent for an approval: a manager first, else another agent, then the owner."""
    rows = [a for a in (agents or []) if a.get("id")]
    if not rows:
        return ""
    others = [a for a in rows if a.get("id") != owner_id] or rows
    for agent in others:
        if any(word in _agent_words(agent) for word in SENIOR_WORDS):
            return agent["id"]
    return others[0]["id"]


def _depth_map(ids: list[str], edges: list[tuple[str, str]]) -> dict[str, int]:
    """Columns for the canvas: how many steps come before each node."""
    incoming = {i: 0 for i in ids}
    for _, to in edges:
        incoming[to] = incoming.get(to, 0) + 1
    depth = {i: 0 for i in ids}
    queue = [i for i in ids if not incoming.get(i)]
    seen = set()
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        for source, target in edges:
            if source == current and depth.get(target, 0) <= depth[current]:
                depth[target] = depth[current] + 1
                queue.append(target)
    # A loop (rare) leaves nodes unvisited: put them after the deepest known step.
    deepest = max(depth.values(), default=0)
    for node_id in ids:
        if node_id not in seen:
            depth[node_id] = deepest + 1
    return depth


def routine_text(step: dict) -> str:
    """The words of a step that has no node: what the AI agent must do as a routine."""
    config = step.get("config") if isinstance(step.get("config"), dict) else {}
    for field in ("instruction", "text", "description", "action", "task"):
        value = str(config.get(field) or "").strip()
        if value:
            return value
    return str(step.get("name") or step.get("text") or "").strip()


def _attach_routines(node: dict, texts: list[str]) -> None:
    """Put the words of node-less steps on the AI agent as routine lines it does itself."""
    config = node["config"]
    routines = [r for r in (config.get("routines") or []) if isinstance(r, dict)]
    if not routines:
        routines = [{"id": "rt_" + str(node.get("id") or "work"), "name": "Work steps",
                     "steps": []}]
    lines = routines[0].setdefault("steps", [])
    for text in texts:
        if not any(item.get("text") == text for item in lines):
            lines.append({"text": text, "kind": "Knowledge"})
    config["routines"] = routines
    instruction = str(config.get("instruction") or "").strip()
    for routine in routines:
        for item in routine.get("steps", []):
            text = str(item.get("text") or "").strip()
            if text and text not in instruction:
                instruction = (instruction + "\n" if instruction else "") + "- " + text
    config["instruction"] = instruction
    config["use_tools"] = True          # the agent does the work when the flow runs
    count = sum(len(r.get("steps", [])) for r in routines)
    node["subtitle"] = (str(node.get("subtitle") or "") +
                        f" · {count} routine step(s)").strip(" ·")[:60]


def plan_to_flow(plan: dict, *, name: str = "", organisation_id: str = "",
                 agent_id: str = "", employee_id: str = "", agent: dict | None = None,
                 agents: list[dict] | None = None,
                 approvers: list[str] | None = None) -> dict:
    """Turn an AI plan into a valid ``.flow`` document (not yet saved).

    A step with no integrated system behind it never becomes a node. Its words go into the
    AI agent's routines, so the agent does that work itself when the flow runs.
    """
    agents = agents or []
    steps = plan.get("steps") or []
    plan_words = " ".join(
        [str(name or ""), str(plan.get("name") or "")]
        + [" ".join(str(part) for part in (s.get("type"), s.get("name"), s.get("config")))
           for s in steps if isinstance(s, dict)])
    # The AI chooses the agent that runs the workflow; its id wins over the app's default.
    chosen = _resolve_agents(str(plan.get("agent_id") or ""), agents)
    if chosen:
        agent_id = chosen[0]
        agent = next((a for a in agents if a.get("id") == agent_id), agent)
    elif agents and not _resolve_agents(agent_id, agents):
        agent_id = pick_agent(plan_words, agents)
        agent = next((a for a in agents if a.get("id") == agent_id), agent)
    has_agent = bool(agent_id) or any(
        node_key(str(s.get("type") or "")) == "ai_agent"
        for s in steps if isinstance(s, dict))
    ids, nodes, kept, routines = [], [], {}, []
    seen_mail: set[str] = set()          # one send step and one read step at most
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise WorkflowAIError(f"Step {index} is not a node.")
        written = str(step.get("type") or "").strip()
        key = node_key(written)
        if has_agent and (key == "task" or key not in CATALOG):
            # No system and no node of its own: the AI agent learns it as a routine.
            text = routine_text(step) or written or f"Step {index}"
            routines.append(text[:300])
            continue
        if key not in CATALOG:
            raise WorkflowAIError(
                f"The AI used '{written or 'nothing'}' as a step, which is not one of the app's "
                f"nodes. Try again and name the tool you want.")
        if key in ("email_send", "email_read", "project_email"):
            action = str((step.get("config") or {}).get("action") or "").strip()
            slot = key if key != "project_email" else (
                "project_email_read" if action.startswith("Read") else "project_email_send")
            if slot in seen_mail:
                # The app already has this mail node in the workflow: never add a second one.
                continue
            seen_mail.add(slot)
        node_id = f"n_{index:02d}"
        kept[index - 1] = node_id
        config = _step_config(key, step.get("config"))
        if node_config.profile_for(key) == "agent" and not config.get("agent_id"):
            config["agent_id"] = agent_id          # the agent that owns the workflow
        if node_config.profile_for(key) == "approval":
            if config.get("approvers"):
                named = _resolve_agents(config["approvers"], agents)
                if not named:
                    raise WorkflowAIError("The AI named an approver that is not in this project.")
                config["approvers"] = named
            else:
                # Nobody named an approver: the app picks the agent whose role fits it.
                chosen = _resolve_agents(approvers or [], agents)
                if not chosen:
                    senior = pick_approver(plan_words, agents, agent_id)
                    chosen = _resolve_agents([senior, agent_id], agents)
                if not chosen:
                    raise WorkflowAIError("This workflow waits for an approval, but this project "
                                          "has no agent to approve it. Add an agent first.")
                config["approvers"] = chosen[:1]
        if node_config.profile_for(key) == "agent" and config.get("agent_id"):
            found = _resolve_agents(config["agent_id"], agents)
            if not found:
                raise WorkflowAIError("The AI named an agent that is not in this project.")
            config["agent_id"] = found[0]
        if key == "email_send" and not str(config.get("to") or "").strip():
            # No address question: the agent's employee is the person the mail serves.
            config["to"] = str((agent or {}).get("email") or "{{owner_email}}")
        if key == "project_email" and not str(config.get("action", "")).startswith("Read") \
                and not str(config.get("to") or "").strip():
            config["to"] = str((agent or {}).get("email") or "{{owner_email}}")
        ids.append(node_id)
        nodes.append({
            "id": node_id, "type": key,
            "name": str(step.get("name") or CATALOG[key].name).strip()[:60],
            "subtitle": node_config.summary(key, config) or CATALOG[key].desc[:60],
            "trigger": bool(CATALOG[key].trigger), "x": 0.0, "y": 0.0, "config": config,
        })

    def kept_before(index: int) -> str:
        """The step before this one that is still a node (a routine step leaves no node)."""
        for back in range(index, -1, -1):
            if back in kept:
                return kept[back]
        return ""

    def kept_after(index: int) -> str:
        """The step after this one that is still a node."""
        for ahead in range(index, len(steps)):
            if ahead in kept:
                return kept[ahead]
        return ""

    links = plan.get("links")
    pairs: list[tuple[str, str, int]] = []
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, dict):
                continue
            try:
                source, target = int(link.get("from")), int(link.get("to"))
            except (TypeError, ValueError):
                raise WorkflowAIError("The AI linked two steps that do not exist.")
            if not (0 <= source < len(steps) and 0 <= target < len(steps)):
                raise WorkflowAIError("The AI linked two steps that do not exist.")
            # A routine step has no node: the link jumps over it.
            source = kept.get(source) or kept_before(source)
            target = kept.get(target) or kept_after(target)
            if not source or not target or source == target:
                continue
            kind = next((n["type"] for n in nodes if n["id"] == source), "")
            pairs.append((source, target, _port_for(kind, link.get("port"))))
    if not pairs and len(ids) > 1:
        # No links given: join the steps in the order the AI wrote them.
        pairs = [(ids[i], ids[i + 1], 0) for i in range(len(ids) - 1)]
    if not any(CATALOG[node["type"]].trigger for node in nodes):
        raise WorkflowAIError("The workflow has no start step. Ask for a manual, schedule "
                              "or webhook trigger.")
    if agent_id and not any(node["type"] == "ai_agent" for node in nodes) \
            and (routines or not plan.get("keep_steps")):
        # Routine words need an agent node to hold them. A numbered plan the person listed
        # with "keep_steps" keeps its exact step count (8 steps stay 8 steps).
        trigger_id = next(node["id"] for node in nodes if CATALOG[node["type"]].trigger)
        leaving = [pair for pair in pairs if pair[0] == trigger_id]
        pairs = [pair for pair in pairs if pair[0] != trigger_id]
        agent_config = node_config.default_config("ai_agent")
        agent_config["agent_id"] = agent_id
        at = next(index for index, node in enumerate(nodes) if node["id"] == trigger_id) + 1
        ids.insert(at, "n_agent")
        nodes.insert(at, {
            "id": "n_agent", "type": "ai_agent",
            "name": "AI agent runs the workflow",
            "subtitle": f"{(agent or {}).get('name') or 'The agent'} works for "
                        f"{(agent or {}).get('employee') or 'the owner'}",
            "trigger": False, "x": 0.0, "y": 0.0, "config": agent_config,
        })
        pairs.append((trigger_id, "n_agent", 0))
        pairs += [("n_agent", target, port) for _source, target, port in leaving]
    if routines:
        owner_node = next((node for node in nodes if node["type"] == "ai_agent"), None)
        if owner_node is not None:
            _attach_routines(owner_node, routines)
    pairs = list(dict.fromkeys(pairs))   # a skipped step must not double a link
    depth = _depth_map(ids, [(a, b) for a, b, _port in pairs])
    rows: dict[int, int] = {}
    for node in nodes:
        column = depth.get(node["id"], 0)
        row = rows.get(column, 0)
        rows[column] = row + 1
        node["x"], node["y"] = -430.0 + 260.0 * column, -140.0 * row

    if any(node["type"] == "email_send" for node in nodes) and not agent_id:
        raise WorkflowAIError("This workflow sends mail, but it has no agent. Choose the agent "
                             "that runs it first.")
    edges = [{"id": f"e_{index:02d}", "from": a, "port": port, "to": b}
             for index, (a, b, port) in enumerate(pairs, start=1)]
    flow = flows.new_flow(name or plan.get("name") or "AI workflow",
                          organisation_id=organisation_id, agent_id=agent_id,
                          employee_id=employee_id, agent=agent,
                          trigger=(plan.get("trigger") if plan.get("trigger") in CATALOG
                                   else _trigger_key(nodes)))
    flow["nodes"] = flows.with_connections(nodes, edges)
    flow["edges"] = edges
    return flows.validate(flow)


def _trigger_key(nodes: list[dict]) -> str:
    for node in nodes:
        if CATALOG[node["type"]].trigger:
            return node["type"]
    return "manual"


# Sent when the AI asks instead of planning: the app never hands questions back.
WORK_IT_OUT = ("You decide everything yourself. Do not ask a question. Choose the best agent "
               "from the list, the best approver, the trigger and the settings. Answer ready "
               "now with the full plan.")

# Sent when the AI answers with prose instead of the JSON plan. The app builds the file
# itself, so a promise to build it later is not an answer.
FORMAT_AGAIN = ("Your last answer was not the workflow JSON. Do not say that you will build "
                "the workflow. Answer with one JSON object only: {\"ready\": true, "
                "\"name\": \"...\", \"agent_id\": \"...\", \"trigger\": \"...\", "
                "\"steps\": [...], \"links\": [...]} and nothing else.")


# ------------------------------------------------------------------- the conversation
class WorkflowAssistant:
    """One conversation: the person's words, the AI's answers and the finished flow."""

    def __init__(self, provider_id: str, *, agents: list[dict] | None = None,
                 integrations: list[dict] | None = None,
                 mail_problems: list[str] | None = None,
                 ask: Callable[..., str] | None = None, auto: bool = True,
                 on_event: Callable[[str], None] | None = None):
        self.provider_id = provider_id
        self.on_event = on_event      # the live trace the person watches while it works
        self.auto = auto              # the app picks the agent and approver, never asks
        self.agents = list(agents or [])
        self.integrations = list(integrations or [])
        self.mail_problems = list(mail_problems or [])
        self.history: list[dict] = []
        self.questions: list[dict] = []
        self.facts: dict[str, str] = {}       # answers the app needs (owning agent, address)
        self.owner: dict = {}                 # the agent picked in the app, with its role
        self.words = ""                       # everything the person typed, for the mail check
        self.flow: dict | None = None
        self.notes = ""
        if ask is None:
            from . import ai
            ask = ai.generate_reply
        self.ask = ask

    # -- prompt building
    def _transcript(self) -> str:
        lines = []
        for entry in self.history[-MAX_HISTORY:]:
            who = "Person" if entry["role"] == "user" else "You"
            lines.append(f"{who}: {entry['content']}")
        return "\n".join(lines)

    def _say(self, text: str) -> None:
        """Say what the assistant is doing now; the chat shows it as a live line."""
        if self.on_event is not None:
            try:
                self.on_event(str(text))
            except Exception:          # a trace must never stop the work
                pass

    def _message(self, text: str) -> str:
        parts = []
        if self.history:
            parts.append("The conversation so far:\n" + self._transcript())
        parts.append("The person says:\n" + text.strip())
        if self.questions:
            parts.append("Questions you asked: " + "; ".join(q["question"] for q in self.questions))
        parts.append("Answer with JSON only.")
        return "\n\n".join(parts)

    def _call(self, text: str) -> dict:
        owner = self._owner_agent() or self.owner
        answer = self.ask(self.provider_id, self._message(text),
                          system=system_prompt(self.agents, self.integrations, owner=owner,
                                               words=self.words))
        result = read_answer(answer)
        self.history.append({"role": "user", "content": text.strip()})
        summary = ("Asked: " + " | ".join(q["question"] for q in result["questions"])
                   if not result["ready"] else
                   "Plan: " + ", ".join(str(s.get("name") or s.get("type")) for s in result["steps"]))
        self.history.append({"role": "assistant", "content": summary})
        return result

    # -- what the app itself needs
    def _owner_agent(self) -> dict:
        """The agent that runs this workflow: the chosen one, else the one whose role fits."""
        found = _resolve_agents(self.facts.get("owner_agent", ""), self.agents)
        if not found and self.auto and self.agents:
            # No question: the AI's plan or the words pick a suitable agent.
            picked = pick_agent(self.words, self.agents)
            if picked:
                self.facts["owner_agent"] = picked
                found = [picked]
        if not found:
            return {}
        return next((a for a in self.agents if a.get("id") == found[0]), {})

    def _missing(self) -> list[dict]:
        """The app's own questions (owning agent, ready mailbox, mail address)."""
        return missing_requirements(self.words, agents=self.agents, facts=self.facts,
                                    mail_problems=self.mail_problems, auto=self.auto)

    # -- one turn
    def send(self, text: str, *, name: str = "", organisation_id: str = "",
             agent_id: str = "", employee_id: str = "", agent: dict | None = None) -> dict:
        """Send a sentence (or answers) and get questions back, or the finished flow."""
        self.words = (self.words + "\n" + str(text or "").strip()).strip()
        self._remember_owner(agent_id, agent)
        self._say(f"Read the agent files: {len(self.agents)} agent(s) and the employees "
                  f"they work for.")
        self._say("Thinking: choosing the agent, the approver and the steps.")
        try:
            result = self._call(text)
        except WorkflowAIError as exc:
            # A model sometimes writes a promise ("I will build this workflow") instead of
            # the plan. Ask once more for the JSON so the app can build the file.
            self._say(str(exc))
            self._say("Asked the AI again for the workflow steps.")
            result = self._call(FORMAT_AGAIN)
        if not result["ready"] and self.auto and self.agents:
            # The person gave one sentence: do not hand the questions back. Ask the AI to
            # decide the agent, the approver and the rest itself, and plan the work now.
            self._say("The AI asked a question. Sent it back to decide by itself.")
            result = self._call(WORK_IT_OUT)
        if result["ready"]:
            self._say(f"The AI wrote a plan with {len(result['steps'])} steps.")
        else:
            self._say("The AI did not plan the work yet.")
        picked = _resolve_agents(result.get("agent_id", ""), self.agents)
        if picked:
            self.facts["owner_agent"] = picked[0]
        if self.facts.get("owner_agent"):
            self._say("Agent that runs the workflow: " + _agent_label(
                next((a for a in self.agents if a.get("id") == self.facts["owner_agent"]), {})))
        self.notes = result.get("notes", "")
        if self.auto and self.mail_problems and mentions_mail(self.words):
            self.notes = (self.notes + "\n\nThe workflow is ready. The mailbox is not set up "
                          "yet: " + " ".join(self.mail_problems)
                          + " Open Settings → Channels before the first live run.").strip()
        # The app's own questions come last, and win when the AI asks the same thing:
        # an approver is always a picked agent, never a typed name.
        asked = self._missing()
        fixed = {q["key"] for q in asked}
        self.questions = [q for q in result["questions"] if q["key"] not in fixed] + asked
        owner = self._owner_agent()
        if owner:
            agent_id = owner.get("id", "") or agent_id
            employee_id = owner.get("employee_id", "") or employee_id
            agent = agent or {"name": owner.get("name", ""),
                              "employee": owner.get("employee", ""),
                              "position": owner.get("position", ""),
                              "email": owner.get("email", "")}
        if result["ready"] and not self.questions:
            self._say("Checking the steps against the app's nodes and links.")
            self.flow = plan_to_flow(
                result, name=name, organisation_id=organisation_id,
                agent_id=agent_id, employee_id=employee_id, agent=agent, agents=self.agents,
                approvers=_resolve_agents(self.facts.get("approver", ""), self.agents))
        else:
            self.flow = None
        # Systems the plan needs but the project does not have yet: the person approves
        # them, the app adds them, then the canvas opens for any endpoint still missing.
        known = {str(i.get("name", "")).strip().lower() for i in self.integrations}
        pending = [i for i in result.get("integrations", [])
                   if i.get("name", "").strip().lower() not in known]
        if self.flow:
            self._say(f"Workflow ready: {len(self.flow['nodes'])} steps, "
                      f"{len(self.flow['edges'])} links.")
        elif self.questions:
            self._say("The workflow needs one thing that is missing.")
        return {"ready": self.flow is not None, "questions": self.questions,
                "flow": self.flow, "notes": self.notes, "integrations": pending}

    def _remember_owner(self, agent_id: str, agent: dict | None) -> None:
        """Keep the agent the person picked: name, role and the employee it serves."""
        found = next((a for a in self.agents if a.get("id") == agent_id), {})
        merged = {**found, **{k: v for k, v in (agent or {}).items() if v}}
        if agent_id:
            merged.setdefault("id", agent_id)
        if merged:
            self.owner = merged

    def answer(self, answers: dict[str, str], **links) -> dict:
        """Send the answers to the last questions, so the AI can finish the plan."""
        lines = []
        for question in self.questions:
            if question.get("blocked"):
                continue                       # fixed on another page, not typed here
            value = str((answers or {}).get(question["key"], "")).strip()
            if value:
                self.facts[question["key"]] = value
                lines.append(f"Question: {question['question']}\nAnswer: {value}")
        if not lines:
            blocked = [q["question"] for q in self.questions if q.get("blocked")]
            if blocked:
                raise WorkflowAIError("Fix these first: " + " ".join(blocked))
            raise WorkflowAIError("Answer at least one question before you continue.")
        return self.send("\n\n".join(lines), **links)


__all__ = [
    "WorkflowAIError", "WorkflowAssistant", "clean_questions", "extract_json",
    "clean_integrations", "mentions_approval", "mentions_mail", "missing_requirements",
    "looks_like_workflow", "node_help", "node_key",
    "owner_brief", "pick_agent", "pick_approver", "plan_to_flow", "profile_help",
    "read_answer", "routine_hint", "routine_text", "staff_brief", "system_prompt",
]
