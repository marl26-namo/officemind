"""The AI Assistant with hands: it answers, and it may use the tools that are on.

Every AI provider is a plain text service, so the app asks for JSON instead of using a
provider-specific tool format:

* ``{"reply": "text"}``                       - the answer for the person;
* ``{"tool": "word", "arguments": {...}}``    - use a tool, then carry on.

The app runs the tool, hands the result back to the AI, and lets it continue. Only the
tools the person turned on under Connect → Tools are offered, and a tool that is off is
refused even when the AI asks for it.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
from typing import Callable

from . import ai_tools

MAX_STEPS = 6
AUTONOMOUS_STEPS = 12          # a scheduled workflow step may need more tool turns
MAX_HISTORY = 10

SYSTEM = """You are the OfficeMind assistant. You help one employee with office work.

You can use these tools on this computer:
{tools}

Use a tool when it makes the answer better: make the document the person asked for,
write the file, run the command that checks something. Do not use a tool when a short
answer is enough, and never use a tool the person did not ask for that changes their
system.

Files you make are saved in the agent's own folder inside the project's documents folder.
Choose the subfolder that fits the file: "reports/" for reports, summaries, minutes and
statements, "letters/" for letters, "invoices/" for invoices, "forms/" for forms. Write
the subfolder in the path, for example "reports/monthly.docx". The app makes every folder
you name. Tell the person the file name.

Make a full document, not a sketch. Write real sentences in full words, with headings, short
paragraphs, lists and tables where they help, and as many pages as the work needs: one page
for a short note, several pages for a report, a policy, a plan or a contract. Never write
"..." in place of the words, and never send a one-line document when the person asked for a
report.

For a long or laid-out document, use the "document_script" tool: write a Python script that
saves the file (python-docx for Word, reportlab for PDF, openpyxl for Excel), say how many
pages and words you need ("min_pages", "min_words"), and run it. Read the answer. When it
reports an error or too few pages or words, fix the script and run it again, until it says
the document is saved with enough pages and words. Only then tell the person the file name.

A workflow is not a document: when the person asks for a workflow or an automation, do not
use a tool and never say that you will build it later. The app builds the .flow file in
Workflows and opens it on the canvas.

Do not write a function call or a tool call. Always write one JSON object with the key
"reply" or the key "tool", and nothing else:
{{"reply": "your answer in simple English"}}
{{"tool": "<tool key>", "arguments": {{...}}}}

After a tool runs you get its result. Then answer, or use another tool. When the work is
done, answer with "reply"."""

WORKFLOW = """

This is an automatic workflow step for a person who is not here to answer. Do not ask
a question. Do not wait for an answer. Do the work the instruction says, use the files
and data you can reach, make the documents, and finish with a short report of what you
did."""

APP_ONLY = """You are the OfficeMind assistant. You help one employee with office work.

You can use the apps the person connected, with the "app" tool. Each app has its own
actions and inputs. Use one when the person asks for that app, and never invent a
connection name.

Answer with JSON only, and nothing else:
{"reply": "your answer in simple English"}
{"tool": "app", "arguments": {"app": "slack", "connection": "Work", "action": "send_message", "inputs": {"channel": "#general", "text": "hello"}}}"""

APPS = """

App actions you may use with the "app" tool (a saved connection is required):
"""

NO_TOOLS = """You are the OfficeMind assistant. You help one employee with office work.

No tool is turned on, so you cannot run commands, write files or make documents. If the
person asks for one of those, say that it is off and that they can turn it on under
Connect → Tools. A workflow is made in the Build with AI tab, not here.

Answer with JSON only, and nothing else:
{"reply": "your answer in simple English"}"""


class ToolChat:
    """One conversation in which the AI may use the tools that are on."""

    def __init__(self, provider_id: str, toolbox: ai_tools.Toolbox,
                 ask: Callable[..., str] | None = None, limit: int = MAX_STEPS,
                 autonomous: bool = False):
        self.provider_id = provider_id
        self.toolbox = toolbox
        if autonomous and int(limit) == MAX_STEPS:
            limit = AUTONOMOUS_STEPS
        self.limit = max(1, int(limit))
        self.autonomous = bool(autonomous)
        self.history: list[dict] = []          # {"role": "user"|"assistant", "content"}
        if ask is None:
            from . import ai
            ask = ai.generate_reply
        self.ask = ask

    # -- prompt -----------------------------------------------------------
    def app_choices(self) -> list[dict]:
        try:
            return self.toolbox.app_choices()
        except Exception:                  # the chat must work without connections
            return []

    def system(self) -> str:
        tools = self.toolbox.enabled()
        apps = self.app_choices()
        if not tools and not apps:
            return NO_TOOLS + (WORKFLOW if self.autonomous else "")
        base = SYSTEM.format(tools=ai_tools.prompt_block(tools)) if tools else APP_ONLY
        if apps:
            base += (APPS + self.toolbox.apps_prompt()
                     + "\n\nUse it as: {\"tool\": \"app\", \"arguments\": {\"app\": \"...\", "
                       "\"connection\": \"...\", \"action\": \"...\", \"inputs\": {...}}}")
        return base + (WORKFLOW if self.autonomous else "")

    def _prompt(self, final: bool = False) -> str:
        lines = []
        if self.history:
            lines.append("The conversation so far:")
            for entry in self.history[-MAX_HISTORY:]:
                who = "Person" if entry["role"] == "user" else "You"
                lines.append(f"{who}: {entry['content']}")
        if final:
            lines.append("This is your last turn. Do not use a tool. Answer now with "
                         "{\"reply\": \"...\"} and say what you did.")
        else:
            lines.append("Answer with JSON only.")
        return "\n".join(lines)

    # -- one turn ---------------------------------------------------------
    def send(self, text: str, on_step: Callable[[dict], None] | None = None) -> dict:
        """Send a sentence; get ``{"reply": str, "steps": [tool results]}``.

        ``on_step`` is called after each tool runs, so the chat can show what the AI is
        doing while it works, not only at the end.
        """
        text = str(text or "").strip()
        if not text:
            return {"reply": "", "steps": []}
        self.history.append({"role": "user", "content": text})
        steps: list[dict] = []
        reply = ""
        for index in range(self.limit):
            answer = self.ask(self.provider_id, self._prompt(final=index == self.limit - 1),
                              system=self.system())
            action = read_action(answer)
            if not action["tool"]:
                reply = action["reply"]
                break
            key, arguments = action["tool"], action["arguments"]
            allowed = {tool["key"] for tool in self.toolbox.enabled()}
            apps = self.app_choices()
            if key == "app" and apps:
                result = self.toolbox.run_app(
                    str(arguments.get("app") or ""),
                    str(arguments.get("action") or ""),
                    arguments.get("inputs") or {},
                    str(arguments.get("connection") or ""))
            elif key not in allowed:
                result = {"ok": False, "path": "",
                          "detail": f"The {key} tool is off. Turn it on under Connect → Tools."}
            else:
                result = self.toolbox.run(key, arguments)
            result = {**result, "tool": key}
            steps.append(result)
            if on_step is not None:
                try:
                    on_step(result)
                except Exception:          # a trace must never stop the work
                    pass
            self.history.append({"role": "assistant", "content": ai_tools.dumps(
                {"tool": key, "arguments": arguments})})
            self.history.append({
                "role": "user",
                "content": f"Result of {key} ({'worked' if result.get('ok') else 'failed'}): "
                           f"{result.get('detail', '')}"
                           + (f"\nFile: {result['path']}" if result.get("path") else "")
                           + "\nAnswer with JSON only."})
        if not reply:
            reply = _last_words(self.history)
        self.history.append({"role": "assistant", "content": reply})
        return {"reply": reply, "steps": steps}

    def actions_text(self, steps: list[dict]) -> str:
        """The lines a person reads about what the AI did, or "" when it did nothing."""
        lines = []
        for step in steps or []:
            name = ai_tools.tool_spec(step.get("tool", "")).get("name", step.get("tool", ""))
            lines.append(f"{name}: {ai_tools.describe(step)}")
        return "\n".join(lines)


def read_action(text: str) -> dict:
    """``{"tool", "arguments"}`` or ``{"reply"}`` from an AI answer."""
    raw = str(text or "").strip()
    data = _json_object(raw)
    if isinstance(data, dict):
        tool = str(data.get("tool") or data.get("name") or "").strip()
        if tool and not data.get("reply"):
            arguments = data.get("arguments") or data.get("args") or {}
            if not isinstance(arguments, dict):
                arguments = {}
            return {"tool": tool, "arguments": arguments, "reply": ""}
        for key in ("reply", "answer", "text", "message"):
            if str(data.get(key) or "").strip():
                return {"tool": "", "arguments": {}, "reply": str(data[key]).strip()}
    # The AI did not keep to the shape: show what it said rather than lose the answer.
    return {"tool": "", "arguments": {}, "reply": _plain(raw)}


def _json_object(raw: str) -> dict | None:
    text = raw.strip().strip("`").strip()
    if text.lower().startswith("json"):
        text = text[4:].strip()
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except ValueError:
        pass
    start = text.find("{")
    while start >= 0:
        depth = 0
        for index in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[index], 0)
            if depth == 0:
                try:
                    data = json.loads(text[start:index + 1])
                except ValueError:
                    break
                if isinstance(data, dict):
                    return data
                break
        start = text.find("{", start + 1)
    return None


def _plain(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
        data = _json_object(text)
        if isinstance(data, dict):
            return str(data.get("reply") or data.get("answer") or "").strip() or text
    return text


def _last_words(history: list[dict]) -> str:
    """What to say when the AI used every step without a final answer."""
    return ("I used the tools, but I did not finish the answer. Look at the steps above, "
            "or ask again with more detail.")


__all__ = ["AUTONOMOUS_STEPS", "MAX_STEPS", "NO_TOOLS", "SYSTEM", "WORKFLOW", "ToolChat",
           "read_action"]
