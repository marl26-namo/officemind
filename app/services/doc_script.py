"""Make a real document by running a Python script, then check it and fix it again.

A long document needs real layout: headings, lists, tables, pages. A short paragraph list is
not always enough, so the AI may write a Python script (python-docx, reportlab, openpyxl),
run it here, read what came out, and fix the script until the file is good.

:func:`build` runs the script in the documents folder, then **checks** the file it made:

* the script must finish with no error (the error text comes back to the AI);
* the file must exist and must open;
* it must have enough words and enough pages for the request.

When the check fails and a ``fix`` function is given, the script is handed back with the
problem, the corrected script is written and run again, up to ``attempts`` times. Without
``fix`` the report goes back to the AI in the chat, and the AI tries again by itself.

Plain Python, no Qt.
"""
from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path
from typing import Callable

MAX_OUTPUT = 3000
WORDS_PER_PAGE = 450        # a full page of body text holds about this many words
SCRIPT_FOLDER = "_scripts"
SUFFIXES = (".docx", ".pdf", ".xlsx")


class ScriptError(ValueError):
    """The script cannot be used. The message is safe to show a person."""


def _clean(path: str) -> str:
    """A file name inside the documents folder, with a known document suffix."""
    text = str(path or "").strip().replace("\\", "/").lstrip("/")
    if not text:
        raise ScriptError("Say which document the script makes, for example reports/report.docx.")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ScriptError("A file must stay inside the documents folder.")
    name = "/".join(parts)[:180]
    if Path(name).suffix.lower() not in SUFFIXES:
        raise ScriptError("The document must end with .docx, .pdf or .xlsx.")
    return name


def _tail(text: str, size: int = MAX_OUTPUT) -> str:
    text = str(text or "").strip()
    return text[-size:]


def inspect(path: Path) -> dict:
    """What the file holds: words, pages and text, or the reason it cannot be opened."""
    suffix = path.suffix.lower()
    empty = {"text": "", "words": 0, "pages": 0}
    try:
        if suffix == ".docx":
            from docx import Document

            doc = Document(str(path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for grid in doc.tables:
                for row in grid.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            text = "\n".join(parts)
            breaks = sum(1 for p in doc.paragraphs
                         if 'w:type="page"' in p._p.xml or "<w:br" in p._p.xml)
            pages = max(1, breaks + 1, math.ceil(len(text.split()) / WORDS_PER_PAGE))
        elif suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
            pages = len(reader.pages)
        elif suffix == ".xlsx":
            from openpyxl import load_workbook

            book = load_workbook(str(path), read_only=True)
            rows = []
            for sheet in book.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    rows.append(" ".join("" if cell is None else str(cell) for cell in row))
            text = "\n".join(rows)
            pages = 1
        else:                                   # pragma: no cover - _clean blocks this
            return {**empty, "problem": "only .docx, .pdf and .xlsx can be checked"}
    except Exception as exc:                    # noqa: BLE001 - shown to the AI
        return {**empty, "problem": f"the file cannot be opened: {exc.__class__.__name__}: {exc}"}
    return {"text": text, "words": len(text.split()), "pages": pages, "problem": ""}


def build(folder, path: str, script: str, *, min_words: int = 0, min_pages: int = 1,
          timeout: int = 60, fix: Callable[[str, dict], str] | None = None,
          attempts: int = 3) -> dict:
    """Run the script, check the document, and try again until the document is good.

    ``folder`` is the folder the script runs in (the agent's documents folder).
    ``fix(script, report)`` returns a corrected script when the check fails.
    The answer: ``{"ok", "path", "attempts", "problems", "words", "pages", "output"}``.
    """
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    name = _clean(path)
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ScriptError("A file must stay inside the documents folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    code = str(script or "").strip()
    if not code:
        raise ScriptError("The AI did not write the script that makes the document.")
    min_words = max(0, int(min_words or 0))
    min_pages = max(1, int(min_pages or 1))
    timeout = max(5, min(300, int(timeout or 60)))
    attempts = max(1, min(5, int(attempts or 1)))
    script_path = root / SCRIPT_FOLDER / (target.stem.replace(" ", "_")[:60] + ".py")
    script_path.parent.mkdir(parents=True, exist_ok=True)
    report: dict = {"ok": False, "path": str(target), "attempts": 0, "problems": [],
                    "words": 0, "pages": 0, "output": "", "script": code}
    for attempt in range(1, attempts + 1):
        report["attempts"] = attempt
        script_path.write_text(code, encoding="utf-8")
        try:
            done = subprocess.run([sys.executable, str(script_path)], cwd=str(root),
                                  capture_output=True, text=True, timeout=timeout)
            out, err = (done.stdout or "").strip(), (done.stderr or "").strip()
            code_ok = done.returncode == 0
        except subprocess.TimeoutExpired:
            out, err, code_ok = "", f"the script ran longer than {timeout} seconds", False
        report["output"] = _tail("\n".join(part for part in (out, err) if part))
        problems: list[str] = []
        report["words"] = report["pages"] = 0
        if not code_ok:
            problems.append("the script failed.")
        elif not target.exists():
            problems.append(f"the script did not save {name}. Save it with that exact name, "
                            f"inside the folder the script runs in.")
        else:
            seen = inspect(target)
            report["words"], report["pages"] = seen.get("words", 0), seen.get("pages", 0)
            report["text"] = seen.get("text", "")[:1200]
            if seen.get("problem"):
                problems.append(seen["problem"])
            elif report["words"] < min_words:
                problems.append(f"the document has {report['words']} word(s), but "
                                f"{min_words} are needed. Write the full text.")
            if not seen.get("problem") and report["pages"] < min_pages:
                problems.append(f"the document has {report['pages']} page(s), but "
                                f"{min_pages} are needed. Add more detail or a page break.")
        report["problems"] = problems
        if not problems:
            report["ok"] = True
            report["output"] = report["output"] or "the script ran with no error"
            break
        if fix is None or attempt >= attempts:
            break
        fixed = fix(code, report)
        if not isinstance(fixed, str) or not fixed.strip() or fixed.strip() == code:
            break
        code = fixed.strip()
        report["script"] = code
    return report


def report_line(report: dict) -> str:
    """One line for the AI: what the script did and what is still wrong."""
    if report.get("ok"):
        return (f"Saved {Path(report.get('path', '')).name} with "
                f"{report.get('words', 0)} word(s) on {report.get('pages', 0)} page(s).")
    problems = "; ".join(report.get("problems") or ["the document is not ready."])
    output = str(report.get("output") or "").strip()
    line = f"Attempt {report.get('attempts', 1)} failed: {problems}"
    if output and not report.get("ok"):
        line += f"\nOutput from the script:\n{output}"
    return line


__all__ = ["MAX_OUTPUT", "SCRIPT_FOLDER", "ScriptError", "build", "inspect", "report_line"]
