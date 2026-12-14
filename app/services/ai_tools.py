"""Tools the AI Assistant may use on this computer, switched on one by one.

The person opens **Connect → Tools** and turns on what the AI may do: run a command,
create and edit a file, make a Word document, a PDF or an Excel sheet. Every tool is
**off** until it is turned on, and the state is saved in the project, so a backup keeps
it.

Files are written to the project's ``documents`` folder. A path from the AI can never
leave that folder.

Plain Python, no Qt: usable headless and covered by tests.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

STATE_FILE = "settings/tools.json"
OUTPUT_FOLDER = "documents"
MAX_OUTPUT = 4000

# Each tool: key, the name a person reads, an icon, what it does and how to use it.
TOOLS = (
    {"key": "run_commands", "name": "Run commands", "icon": "code",
     "desc": "Lets the AI run a command on this computer, such as python, pip or git, "
             "and read the answer.",
     "args": '{"command": "python --version"}'},
    {"key": "edit_files", "name": "Create and edit files", "icon": "file",
     "desc": "Lets the AI write a text file, add to it, or read one. Files stay in the "
             "project's documents folder.",
     "args": '{"path": "notes.txt", "content": "text", "mode": "write"}  mode is '
             '"write" (replace), "append" or "read"'},
    {"key": "word", "name": "Word documents", "icon": "note",
     "desc": "Lets the AI make a .docx file with a title, paragraphs and a table. A line "
             "that starts with # or ## is a heading, - or * is a bullet, and [page break] "
             "starts a new page. A long text makes as many pages as it needs.",
     "args": '{"path": "report.docx", "title": "Report", "paragraphs": ["..."], '
             '"table": {"headers": ["A"], "rows": [["1"]]}}'},
    {"key": "document_script", "name": "Documents by script", "icon": "code",
     "desc": "Lets the AI write and run a Python script that builds a full document (Word, "
             "PDF or Excel) with headings, lists, tables and as many pages as the work "
             "needs. The app runs the script, checks the file and reports the page and word "
             "count and any error, so the AI can fix the script and run it again until the "
             "document is good.",
     "args": '{"path": "reports/report.docx", "script": "<python code that saves the '
             'file>", "min_pages": 2, "min_words": 600, "timeout": 60}'},
    {"key": "pdf", "name": "PDF documents", "icon": "file",
     "desc": "Lets the AI make a .pdf file with a title, paragraphs and a table.",
     "args": '{"path": "report.pdf", "title": "Report", "paragraphs": ["..."], '
             '"table": {"headers": ["A"], "rows": [["1"]]}}'},
    {"key": "excel", "name": "Excel spreadsheets", "icon": "table",
     "desc": "Lets the AI make an .xlsx sheet with headers and rows.",
     "args": '{"path": "sheet.xlsx", "sheet": "Sheet1", "headers": ["Name"], '
             '"rows": [["Ada"]]}'},
)

KEYS = tuple(tool["key"] for tool in TOOLS)
DEFAULTS = {key: False for key in KEYS}


def tool_spec(key: str) -> dict:
    return next((t for t in TOOLS if t["key"] == key), {})


class ToolError(ValueError):
    """A tool could not do its work. The message is safe to show a person."""


def _clean_name(relative: str, suffix: str = "") -> str:
    """A file name inside the output folder, with the expected suffix."""
    text = str(relative or "").strip().replace("\\", "/").lstrip("/")
    if not text:
        raise ToolError("The AI did not say which file to make.")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ToolError("A file must stay inside the documents folder.")
    name = "/".join(parts)[:150]
    if suffix and not name.lower().endswith(suffix):
        name += suffix
    return name


class Toolbox:
    """The tools of one project, with the on/off state saved in the workspace.

    A ``role`` (the job of the agent's employee, for example "Secretary") keeps every
    file in that job's own folder: ``documents/secretary/``. Reports go in its
    ``reports`` subfolder.
    """

    def __init__(self, workspace=None, role: str = ""):
        self.workspace = workspace
        self.role = str(role or "").strip()

    # -- state -----------------------------------------------------------
    def states(self) -> dict[str, bool]:
        saved = {}
        if self.workspace is not None:
            try:
                saved = self.workspace.read_json(STATE_FILE, {}) or {}
            except Exception:                       # a damaged file must not stop the app
                saved = {}
        if not isinstance(saved, dict):
            saved = {}
        return {key: bool(saved.get(key, DEFAULTS[key])) for key in KEYS}

    def is_on(self, key: str) -> bool:
        return self.states().get(key, False)

    def set_on(self, key: str, on: bool) -> dict[str, bool]:
        if key not in DEFAULTS:
            raise ToolError(f"'{key}' is not a tool of this app.")
        states = self.states()
        states[key] = bool(on)
        if self.workspace is not None:
            self.workspace.write_json(STATE_FILE, states)
        return states

    def enabled_keys(self) -> list[str]:
        states = self.states()
        return [key for key in KEYS if states[key]]

    def enabled(self) -> list[dict]:
        states = self.states()
        return [tool for tool in TOOLS if states[tool["key"]]]

    # -- files -----------------------------------------------------------
    def role_folder(self) -> str:
        """``secretary`` for a Secretary, or '' when no role is set."""
        cleaned = re.sub(r"[^a-z0-9]+", "_", self.role.lower()).strip("_")
        return cleaned

    def folder(self) -> Path:
        """Where the tools write: ``documents/<role>`` (or the documents folder).

        The ``reports`` subfolder is made at the same time, so a report has a place.
        """
        name = OUTPUT_FOLDER
        role = self.role_folder()
        if role:
            name = f"{OUTPUT_FOLDER}/{role}"
        if self.workspace is not None:
            path = self.workspace.folder(name)
        else:
            path = Path.home() / "Documents" / "OfficeMind" / "AI files"
            if role:
                path = path / role
        path.mkdir(parents=True, exist_ok=True)
        if role:
            (path / "reports").mkdir(parents=True, exist_ok=True)
        return path

    def path_for(self, relative: str, suffix: str = "") -> Path:
        folder = self.folder()
        target = (folder / _clean_name(relative, suffix)).resolve()
        if not target.is_relative_to(folder.resolve()):
            raise ToolError("A file must stay inside the documents folder.")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    # -- app actions -----------------------------------------------------
    def app_choices(self) -> list[dict]:
        """The saved connections and the actions the AI may call, or ``[]``.

        This is the Activepieces idea: a piece's actions become tools of the agent.
        Only a saved connection is offered, because a key never goes in a prompt.
        """
        if self.workspace is None:
            return []
        try:
            from .connections import ConnectionStore
            from ..automation.integrations import default_registry
            store = ConnectionStore(self.workspace)
        except Exception:                   # the assistant still works without them
            return []
        out = []
        for integration in default_registry().all():
            kind = str(integration.connection_type or "")
            if not kind:
                continue
            try:
                connections = store.list(kind)
            except Exception:
                continue
            for connection in connections:
                out.append({
                    "app": integration.key,
                    "name": integration.name,
                    "connection": connection.get("name", ""),
                    "connection_id": connection.get("id", ""),
                    "actions": [{"key": action.key, "name": action.name,
                                 "inputs": [field.key for field in action.inputs]}
                                for action in integration.actions()],
                })
        return out

    def run_app(self, app: str, action: str, arguments: dict | None = None,
                connection: str = "", executor=None) -> dict:
        """Call one action of a saved connection. Never raises for a tool error."""
        from ..automation.integrations import IntegrationError, IntegrationExecutor
        choices = self.app_choices()
        wanted = str(app or "").strip().lower()
        matches = [c for c in choices
                   if wanted in (c["app"].lower(), c["name"].lower())]
        if not matches:
            return {"ok": False, "path": "",
                    "detail": f"No saved connection for '{app}'. Add it under "
                              f"Integrations first."}
        if connection:
            name = str(connection).strip().lower()
            picked = [c for c in matches
                      if name in (c["connection"].lower(), c["connection_id"].lower())]
            if not picked:
                return {"ok": False, "path": "",
                        "detail": f"There is no saved {matches[0]['name']} connection "
                                  f"named '{connection}'."}
            chosen = picked[0]
        elif len(matches) == 1:
            chosen = matches[0]
        else:
            names = ", ".join(c["connection"] for c in matches)
            return {"ok": False, "path": "",
                    "detail": f"Say which {matches[0]['name']} connection to use: {names}."}
        action_key = str(action or "").strip()
        if action_key not in {a["key"] for a in chosen["actions"]}:
            names = ", ".join(a["key"] for a in chosen["actions"])
            return {"ok": False, "path": "",
                    "detail": f"'{action}' is not an action of {chosen['name']}. "
                              f"Choose one of: {names}."}
        try:
            from .connections import ConnectionStore
            credentials = ConnectionStore(self.workspace).values(chosen["connection_id"])
            runner = executor or IntegrationExecutor()
            result = runner.run(chosen["app"], action_key, dict(arguments or {}),
                                credentials=credentials)
            return {"ok": True, "path": "",
                    "detail": f"{chosen['name']} {action_key}: "
                              f"{dumps(result.data)[:MAX_OUTPUT]}"}
        except IntegrationError as exc:
            return {"ok": False, "path": "",
                    "detail": f"{chosen['name']} failed: {exc}"}
        except Exception as exc:            # noqa: BLE001 - shown to the person
            return {"ok": False, "path": "",
                    "detail": f"{chosen['name']} failed: {exc.__class__.__name__}: {exc}"}

    def apps_prompt(self) -> str:
        """What the AI reads about the saved app actions, one line each."""
        lines = []
        for choice in self.app_choices():
            actions = ", ".join(f"{a['key']}({', '.join(a['inputs']) or 'no input'})"
                                for a in choice["actions"])
            lines.append(f'- "{choice["app"]}" ({choice["name"]}) through the saved '
                         f'connection "{choice["connection"]}": {actions}')
        return "\n".join(lines)

    # -- run -------------------------------------------------------------
    def run(self, key: str, arguments: dict | None = None) -> dict:
        """Run one tool. ``{"ok", "detail", "path"}``; never raises for a tool error."""
        if key not in DEFAULTS:
            return {"ok": False, "detail": f"'{key}' is not a tool of this app.", "path": ""}
        if not self.is_on(key):
            return {"ok": False, "path": "",
                    "detail": f"The {tool_spec(key)['name']} tool is off. Turn it on under "
                              f"Connect → Tools."}
        args = dict(arguments or {})
        try:
            if key == "run_commands":
                return self._run_command(args)
            if key == "edit_files":
                return self._edit_file(args)
            if key == "word":
                return self._word(args)
            if key == "document_script":
                return self._document_script(args)
            if key == "pdf":
                return self._pdf(args)
            if key == "excel":
                return self._excel(args)
        except ToolError as exc:
            return {"ok": False, "detail": str(exc), "path": ""}
        except Exception as exc:                    # noqa: BLE001 - shown to the person
            return {"ok": False, "path": "",
                    "detail": f"{tool_spec(key)['name']} failed: {exc.__class__.__name__}: {exc}"}
        return {"ok": False, "detail": "The tool did nothing.", "path": ""}

    def _run_command(self, args: dict) -> dict:
        command = str(args.get("command") or args.get("cmd") or "").strip()
        if not command:
            raise ToolError("The AI did not give a command to run.")
        timeout = args.get("timeout") or 60
        try:
            timeout = max(5, min(300, int(timeout)))
        except (TypeError, ValueError):
            timeout = 60
        done = subprocess.run(command, shell=True, cwd=str(self.folder()),
                              capture_output=True, text=True, timeout=timeout)
        out = (done.stdout or "").strip()
        err = (done.stderr or "").strip()
        detail = "\n".join(part for part in (out, ("Error: " + err) if err else "") if part)
        detail = detail[:MAX_OUTPUT] or "(the command printed nothing)"
        return {"ok": done.returncode == 0,
                "detail": f"exit code {done.returncode}\n{detail}", "path": ""}

    def _edit_file(self, args: dict) -> dict:
        mode = str(args.get("mode") or "write").strip().lower()
        target = self.path_for(str(args.get("path") or ""))
        content = args.get("content")
        content = "" if content is None else str(content)
        if mode == "read":
            if not target.exists():
                raise ToolError(f"{target.name} does not exist yet.")
            return {"ok": True, "detail": target.read_text(encoding="utf-8")[:MAX_OUTPUT],
                    "path": str(target)}
        if mode == "append":
            with target.open("a", encoding="utf-8") as handle:
                handle.write(content)
            return {"ok": True, "detail": f"Added to {target.name}.", "path": str(target)}
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "detail": f"Saved {target.name} ({len(content)} characters).",
                "path": str(target)}

    # -- documents --------------------------------------------------------
    @staticmethod
    def _paragraphs(args: dict) -> list[str]:
        raw = args.get("paragraphs") or args.get("content") or []
        if isinstance(raw, str):
            raw = raw.splitlines()
        return [str(item) for item in raw if str(item).strip()]

    @staticmethod
    def _table(args: dict) -> tuple[list, list]:
        table = args.get("table") or {}
        if not isinstance(table, dict):
            return [], []
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = [[str(c) for c in row] for row in (table.get("rows") or []) if isinstance(row, list)]
        return headers, rows

    def _word(self, args: dict) -> dict:
        from docx import Document

        target = self.path_for(str(args.get("path") or "document"), ".docx")
        doc = Document()
        title = str(args.get("title") or "").strip()
        if title:
            doc.add_heading(title, level=0)
        from .office_files import add_word_line

        for text in self._paragraphs(args):
            add_word_line(doc, text)          # # heading, ## heading, - bullet, page break
        headers, rows = self._table(args)
        if headers or rows:
            width = max(len(headers), max((len(r) for r in rows), default=0))
            grid = doc.add_table(rows=0, cols=max(1, width))
            grid.style = "Table Grid"
            if headers:
                cells = grid.add_row().cells
                for index, value in enumerate(headers[:width]):
                    cells[index].text = value
            for row in rows:
                cells = grid.add_row().cells
                for index, value in enumerate(row[:width]):
                    cells[index].text = value
        doc.save(str(target))
        return {"ok": True, "detail": f"Saved {target.name}.", "path": str(target)}

    def _document_script(self, args: dict) -> dict:
        """Run the AI's Python script, check the file, and say what still needs a fix."""
        from . import doc_script

        folder = self.folder()
        target = self.path_for(str(args.get("path") or "document"))
        try:
            report = doc_script.build(
                folder, str(target.relative_to(folder)), str(args.get("script") or ""),
                min_words=args.get("min_words") or 0,
                min_pages=args.get("min_pages") or 1,
                timeout=args.get("timeout") or 60)
        except doc_script.ScriptError as exc:
            raise ToolError(str(exc)) from None
        return {"ok": bool(report.get("ok")), "detail": doc_script.report_line(report),
                "path": str(target) if report.get("ok") else ""}

    def _pdf(self, args: dict) -> dict:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import (
            Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
        )

        target = self.path_for(str(args.get("path") or "document"), ".pdf")
        styles = getSampleStyleSheet()
        story = []
        title = str(args.get("title") or "").strip()
        if title:
            story += [Paragraph(_escape(title), styles["Title"]), Spacer(1, 12)]
        for text in self._paragraphs(args):
            story += [Paragraph(_escape(text), styles["BodyText"]), Spacer(1, 8)]
        headers, rows = self._table(args)
        if headers or rows:
            data = ([headers] if headers else []) + rows
            table = Table(data, repeatRows=1 if headers else 0)
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story += [Spacer(1, 10), table]
        if not story:
            story = [Paragraph("(empty document)", styles["BodyText"])]
        document = SimpleDocTemplate(str(target), pagesize=A4, title=title or target.stem)
        document.build(story)
        return {"ok": True, "detail": f"Saved {target.name}.", "path": str(target)}

    def _excel(self, args: dict) -> dict:
        from openpyxl import Workbook, load_workbook

        target = self.path_for(str(args.get("path") or "sheet"), ".xlsx")
        headers = [str(h) for h in (args.get("headers") or [])]
        rows = [[c for c in row] for row in (args.get("rows") or []) if isinstance(row, list)]
        mode = str(args.get("mode") or "write").strip().lower()
        if mode == "append" and target.exists():
            book = load_workbook(str(target))
            sheet = book[args["sheet"]] if args.get("sheet") in book.sheetnames else book.active
        else:
            book = Workbook()
            sheet = book.active
            sheet.title = str(args.get("sheet") or "Sheet1")[:31]
            if headers:
                sheet.append(headers)
        for row in rows:
            sheet.append(row)
        book.save(str(target))
        return {"ok": True,
                "detail": f"Saved {target.name} with {len(rows)} row(s) of data.",
                "path": str(target)}


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def prompt_block(tools: list[dict]) -> str:
    """What the AI reads about the tools it may use, one line each."""
    lines = []
    for tool in tools:
        lines.append(f'- "{tool["key"]}" ({tool["name"]}): {tool["desc"]} '
                     f"Arguments: {tool['args']}")
    return "\n".join(lines)


def describe(result: dict) -> str:
    """One short line a person reads about what a tool did."""
    ok = bool(result.get("ok"))
    path = str(result.get("path") or "")
    name = Path(path).name if path else ""
    detail = str(result.get("detail") or "").strip().splitlines()
    first = detail[0] if detail else ""
    if not ok:
        return "Failed: " + (first or "the tool did not finish")
    return first or (f"Saved {name}" if name else "Done")


def dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


__all__ = ["DEFAULTS", "KEYS", "OUTPUT_FOLDER", "STATE_FILE", "TOOLS", "ToolError",
           "Toolbox", "describe", "prompt_block", "tool_spec"]
