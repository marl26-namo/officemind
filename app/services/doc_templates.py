"""The project's document templates, read before the AI plans a workflow.

The person puts the office's own forms and rules in the project's ``templates``
folder: a PDF, a Word file, a text file or a Markdown file. The AI reads them, so
a "leave workflow" follows the same fields and the same approval order as the
form the office really uses.

A workspace file may be encrypted (an OfficeMind envelope) or a plain upload, so
both shapes are read. Every problem is silent: a missing folder, a damaged file
or a file type without a reader means no notes, and the workflow still builds
from the app's own knowledge. Plain Python, no Qt.
"""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

TEMPLATE_FOLDER = "templates"
LIMIT = 4
MAX_CHARS = 1400
SUFFIXES = (".pdf", ".docx", ".txt", ".md", ".csv", ".json")


def folder(workspace=None) -> Path:
    """Where the templates live: the project's templates folder."""
    if workspace is not None:
        return workspace.folder(TEMPLATE_FOLDER)
    return Path.home() / "Documents" / "OfficeMind" / "AI files" / TEMPLATE_FOLDER


def listed(workspace=None) -> list[str]:
    """The names of the template files, newest first. Never raises."""
    try:
        root = folder(workspace)
        if not root.is_dir():
            return []
        paths = [p for p in root.rglob("*")
                 if p.is_file() and p.suffix.lower() in SUFFIXES]
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [p.name for p in paths]
    except OSError:
        return []


def _data(workspace, root: Path, path: Path) -> bytes:
    """The file's bytes, also when the workspace stored it encrypted."""
    raw = path.read_bytes()
    if raw[:1] != b"{":
        return raw
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return raw
    if not isinstance(envelope, dict) or envelope.get("format") != "officemind.encrypted":
        return raw
    if workspace is None:
        return b""
    relative = path.relative_to(root).as_posix()
    try:
        return workspace.read_bytes(f"{TEMPLATE_FOLDER}/{relative}")
    except Exception:                      # a damaged file is simply not read
        return b""


def _text(suffix: str, data: bytes) -> str:
    """The words inside a template file. Empty when there is no reader."""
    if suffix == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if suffix == ".docx":
        from docx import Document
        doc = Document(BytesIO(data))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for grid in doc.tables:
            for row in grid.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(parts)
    return data.decode("utf-8", "replace")


def read_folder(workspace=None, *, limit: int = LIMIT,
                chars: int = MAX_CHARS) -> list[dict]:
    """A few short notes from the templates folder. Never raises."""
    try:
        root = folder(workspace)
        if not root.is_dir():
            return []
        paths = [p for p in root.rglob("*")
                 if p.is_file() and p.suffix.lower() in SUFFIXES]
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        notes: list[dict] = []
        for path in paths[:max(1, int(limit or LIMIT))]:
            try:
                text = _text(path.suffix.lower(), _data(workspace, root, path))
            except Exception:              # a missing library or a damaged file
                continue
            text = " ".join(str(text or "").split())[:max(200, int(chars or MAX_CHARS))]
            if not text:
                continue
            notes.append({"title": path.name, "snippet": text, "path": str(path)})
        return notes
    except OSError:
        return []


def brief(notes: list[dict] | None) -> str:
    """The notes as one prompt block, ready for the AI. Empty when none were read."""
    rows = [n for n in (notes or []) if isinstance(n, dict) and n.get("snippet")]
    if not rows:
        return ""
    lines = ["The project's document templates (the office's own forms and rules). Follow "
             "their steps, field names and approval order. Never invent a detail that is "
             "not in them or in the person's words:"]
    for note in rows:
        lines.append(f"- {note.get('title', 'Document')}: {note['snippet']}")
    return "\n".join(lines)


__all__ = ["LIMIT", "MAX_CHARS", "SUFFIXES", "TEMPLATE_FOLDER", "brief", "folder",
           "listed", "read_folder"]
