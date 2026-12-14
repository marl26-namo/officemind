"""Real Word, PDF, Excel and database work for a workflow run.

Every file lives in the project's ``documents`` folder. A path from a node can never
leave that folder. The database is a plain SQLite file in the project (``data``
folder), so a project backup carries its data.

Each function returns ``{"path", "detail", ...}`` and raises :class:`OfficeError` with a
message a person can read when something is missing or wrong.

Plain Python, no Qt.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

DOC_FOLDER = "documents"
DATA_FOLDER = "data"
DEFAULT_DB = "data/officemind.db"
MAX_ROWS = 500
MAX_TEXT = 20000
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class OfficeError(ValueError):
    """The node cannot do its work. The message is safe to show a person."""


def folder(workspace=None) -> Path:
    """Where the documents live: the project's documents folder."""
    if workspace is not None:
        return workspace.folder(DOC_FOLDER)
    path = Path.home() / "Documents" / "OfficeMind" / "AI files"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_run_folders(workspace, role: str = "") -> list[str]:
    """Make the folders a run needs, so every document has a clear place.

    ``documents/<role>/`` for the agent's own work, ``documents/<role>/reports/`` for its
    reports, and ``documents/reports/`` for reports that belong to the whole project.
    """
    root = folder(workspace)
    role = str(role or "").strip().strip("/")
    names = ["reports"]
    if role:
        names = [role, f"{role}/reports", *names]
    made = []
    for name in names:
        path = root / name
        path.mkdir(parents=True, exist_ok=True)
        made.append(str(path))
    return made


def _clean(relative: str) -> str:
    text = str(relative or "").strip().replace("\\", "/").lstrip("/")
    if not text:
        raise OfficeError("Choose the file name for this step.")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise OfficeError("A file must stay inside the project's documents folder.")
    return "/".join(parts)[:180]


def target(workspace, relative: str, suffix: str = "") -> Path:
    """A file inside the documents folder, creating its folder."""
    root = folder(workspace)
    name = _clean(relative)
    if suffix and not name.lower().endswith(suffix):
        name += suffix
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise OfficeError("A file must stay inside the project's documents folder.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def copy_file(workspace, source: str, destination: str) -> dict:
    """Copy a file to another place inside the documents folder."""
    src = target(workspace, source)
    if not src.exists():
        raise OfficeError(f"{src.name} does not exist yet. Create it first.")
    dst = target(workspace, destination or src.name)
    if src.resolve() == dst.resolve():
        raise OfficeError("Choose a different name or folder for the copy.")
    dst.write_bytes(src.read_bytes())
    return {"path": str(dst), "detail": f"Copied {src.name} to {dst.name}.",
            "from": str(src), "to": str(dst)}


def _lines(text) -> list[str]:
    """Plain text, or a list, turned into separate paragraphs."""
    if isinstance(text, list):
        return [str(item) for item in text if str(item).strip()]
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _table(headers, rows) -> tuple[list[str], list[list[str]]]:
    if isinstance(headers, str):
        headers = [h.strip() for h in headers.split(",") if h.strip()]
    head = [str(h) for h in (headers or [])]
    body = []
    for row in rows or []:
        if isinstance(row, str):
            row = [cell.strip() for cell in row.split(",")]
        if isinstance(row, (list, tuple)):
            body.append([str(cell) for cell in row])
    return head, body


# A line that starts a new page. A long text needs no marker: it flows on by itself.
_PAGE_BREAKS = ("[page break]", "\\pagebreak", "--- page ---", "=== page ===")


def _is_page_break(line: str) -> bool:
    return line.strip().lower() in _PAGE_BREAKS


def add_word_line(doc, text: str) -> None:
    """One line of a Word file: a heading (#, ##, ###), a bullet (- or *), or a paragraph."""
    line = str(text or "").strip()
    if not line:
        return
    if _is_page_break(line):
        doc.add_page_break()
    elif line.startswith("### "):
        doc.add_heading(line[4:].strip(), level=3)
    elif line.startswith("## "):
        doc.add_heading(line[3:].strip(), level=2)
    elif line.startswith("# "):
        doc.add_heading(line[2:].strip(), level=1)
    elif line.startswith(("- ", "* ")):
        doc.add_paragraph(line[2:].strip(), style="List Bullet")
    elif line.startswith("• "):
        doc.add_paragraph(line[2:].strip(), style="List Bullet")
    else:
        doc.add_paragraph(line)


# ------------------------------------------------------------------ Word
def word_create(workspace, path: str, title: str = "", paragraphs=None, headers=None,
                rows=None) -> dict:
    try:
        from docx import Document
    except ImportError:
        raise OfficeError("Word files need the python-docx package. Install it, then run "
                          "this step again.") from None
    target_path = target(workspace, path, ".docx")
    doc = Document()
    if str(title or "").strip():
        doc.add_heading(str(title).strip(), level=0)
    for text in _lines(paragraphs):
        add_word_line(doc, text)
    head, body = _table(headers, rows)
    if head or body:
        width = max(len(head), max((len(r) for r in body), default=0))
        grid = doc.add_table(rows=0, cols=max(1, width))
        grid.style = "Table Grid"
        if head:
            for index, value in enumerate(head[:width]):
                grid.add_row().cells[index].text = value
        for row in body:
            cells = grid.add_row().cells
            for index, value in enumerate(row[:width]):
                cells[index].text = value
    doc.save(str(target_path))
    return {"path": str(target_path), "detail": f"Saved {target_path.name}."}


def word_read(workspace, path: str) -> dict:
    try:
        from docx import Document
    except ImportError:
        raise OfficeError("Word files need the python-docx package. Install it, then run "
                          "this step again.") from None
    target_path = target(workspace, path, ".docx")
    if not target_path.exists():
        raise OfficeError(f"{target_path.name} does not exist yet.")
    doc = Document(str(target_path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for grid in doc.tables:
        for row in grid.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    text = "\n".join(parts)[:MAX_TEXT]
    return {"path": str(target_path), "text": text,
            "detail": f"Read {target_path.name} ({len(parts)} line(s))."}


def word_replace(workspace, path: str, find: str, replace: str) -> dict:
    try:
        from docx import Document
    except ImportError:
        raise OfficeError("Word files need the python-docx package. Install it, then run "
                          "this step again.") from None
    find = str(find or "")
    if not find:
        raise OfficeError("Enter the text to replace.")
    target_path = target(workspace, path, ".docx")
    if not target_path.exists():
        raise OfficeError(f"{target_path.name} does not exist yet.")
    doc = Document(str(target_path))
    changed = 0
    for paragraph in doc.paragraphs:
        if find in paragraph.text:
            text = paragraph.text.replace(find, str(replace or ""))
            for run in paragraph.runs:
                run.text = ""
            if paragraph.runs:
                paragraph.runs[0].text = text
            else:
                paragraph.add_run(text)
            changed += 1
    for grid in doc.tables:
        for row in grid.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    if find in paragraph.text:
                        text = paragraph.text.replace(find, str(replace or ""))
                        for run in paragraph.runs:
                            run.text = ""
                        if paragraph.runs:
                            paragraph.runs[0].text = text
                        else:
                            paragraph.add_run(text)
                        changed += 1
    doc.save(str(target_path))
    return {"path": str(target_path), "changed": changed,
            "detail": f"Updated {changed} place(s) in {target_path.name}."}


# ------------------------------------------------------------------ PDF
def pdf_create(workspace, path: str, title: str = "", paragraphs=None, headers=None,
               rows=None) -> dict:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                        TableStyle, PageBreak)
    except ImportError:
        raise OfficeError("PDF files need the reportlab package. Install it, then run this "
                          "step again.") from None
    target_path = target(workspace, path, ".pdf")
    styles = getSampleStyleSheet()
    story = []
    clean_title = str(title or "").strip()
    if clean_title:
        story += [Paragraph(_escape(clean_title), styles["Title"]), Spacer(1, 12)]
    for text in _lines(paragraphs):
        line = text.strip()
        if _is_page_break(line):
            story.append(PageBreak())
        elif line.startswith(("## ", "### ")):
            head = line[3:].strip() if line.startswith("## ") else line[4:].strip()
            story += [Paragraph(_escape(head), styles["Heading2"]), Spacer(1, 6)]
        elif line.startswith("# "):
            story += [Paragraph(_escape(line[2:].strip()), styles["Heading1"]), Spacer(1, 8)]
        elif line.startswith(("- ", "* ", "• ")):
            story += [Paragraph(_escape("• " + line[2:].strip()), styles["BodyText"]),
                      Spacer(1, 4)]
        else:
            story += [Paragraph(_escape(line), styles["BodyText"]), Spacer(1, 8)]
    head, body = _table(headers, rows)
    if head or body:
        data = ([head] if head else []) + body
        grid = Table(data, repeatRows=1 if head else 0)
        grid.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story += [Spacer(1, 10), grid]
    if not story:
        story = [Paragraph("(empty document)", styles["BodyText"])]
    doc = SimpleDocTemplate(str(target_path), pagesize=A4, title=clean_title or target_path.stem)
    doc.build(story)
    return {"path": str(target_path), "detail": f"Saved {target_path.name}."}


def pdf_read(workspace, path: str) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise OfficeError("Reading PDF files needs the pypdf package. Install it, then run "
                          "this step again.") from None
    target_path = target(workspace, path, ".pdf")
    if not target_path.exists():
        raise OfficeError(f"{target_path.name} does not exist yet.")
    reader = PdfReader(str(target_path))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)[:MAX_TEXT]
    return {"path": str(target_path), "text": text,
            "detail": f"Read {target_path.name} ({len(reader.pages)} page(s))."}


def pdf_add_page(workspace, path: str, title: str = "", paragraphs=None) -> dict:
    """Add one more page of text to an existing PDF."""
    try:
        from io import BytesIO

        from pypdf import PdfReader, PdfWriter
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError:
        raise OfficeError("Updating PDF files needs the pypdf and reportlab packages. "
                          "Install them, then run this step again.") from None
    target_path = target(workspace, path, ".pdf")
    if not target_path.exists():
        raise OfficeError(f"{target_path.name} does not exist yet. Create it first.")
    styles = getSampleStyleSheet()
    story = []
    if str(title or "").strip():
        story += [Paragraph(_escape(str(title).strip()), styles["Title"]), Spacer(1, 10)]
    for text in _lines(paragraphs):
        story += [Paragraph(_escape(text), styles["BodyText"]), Spacer(1, 6)]
    if not story:
        raise OfficeError("Write the text of the new page.")
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(story)
    buffer.seek(0)
    writer = PdfWriter()
    for page in PdfReader(str(target_path)).pages:
        writer.add_page(page)
    for page in PdfReader(buffer).pages:
        writer.add_page(page)
    with target_path.open("wb") as handle:
        writer.write(handle)
    return {"path": str(target_path), "detail": f"Added a page to {target_path.name}."}


# ------------------------------------------------------------------ Excel
def _excel(workspace, path: str, sheet: str, write: bool):
    try:
        from openpyxl import Workbook, load_workbook
    except ImportError:
        raise OfficeError("Excel files need the openpyxl package. Install it, then run this "
                          "step again.") from None
    target_path = target(workspace, path, ".xlsx")
    if target_path.exists():
        book = load_workbook(str(target_path))
        page = book[sheet] if sheet in book.sheetnames else book.active
        return book, page, target_path, load_workbook
    if not write:
        raise OfficeError(f"{target_path.name} does not exist yet.")
    book = Workbook()
    page = book.active
    page.title = str(sheet or "Sheet1")[:31]
    return book, page, target_path, load_workbook


def excel_create(workspace, path: str, sheet: str = "Sheet1", headers=None, rows=None) -> dict:
    book, page, target_path, _ = _excel(workspace, path, sheet, write=True)
    head, body = _table(headers, rows)
    if head:
        page.append(head)
    for row in body:
        page.append(row)
    book.save(str(target_path))
    return {"path": str(target_path), "detail": f"Saved {target_path.name} with "
                                                f"{len(body)} row(s)."}


def excel_read(workspace, path: str, sheet: str = "", limit: int = 100) -> dict:
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise OfficeError("Excel files need the openpyxl package. Install it, then run this "
                          "step again.") from None
    target_path = target(workspace, path, ".xlsx")
    if not target_path.exists():
        raise OfficeError(f"{target_path.name} does not exist yet.")
    book = load_workbook(str(target_path), data_only=True)
    page = book[sheet] if sheet and sheet in book.sheetnames else book.active
    values = [[cell for cell in row] for row in page.iter_rows(values_only=True)]
    values = values[:max(1, int(limit or 100))]
    header = [str(v) if v is not None else "" for v in values[0]] if values else []
    body = [[v if v is not None else "" for v in row] for row in values[1:]]
    return {"path": str(target_path), "sheet": page.title, "headers": header, "rows": body,
            "detail": f"Read {len(body)} row(s) from {page.title}."}


def excel_append(workspace, path: str, sheet: str = "Sheet1", rows=None) -> dict:
    book, page, target_path, _ = _excel(workspace, path, sheet, write=True)
    body = _table(None, rows)[1]
    for row in body:
        page.append(row)
    book.save(str(target_path))
    return {"path": str(target_path), "detail": f"Added {len(body)} row(s) to "
                                                f"{target_path.name}."}


def excel_update(workspace, path: str, sheet: str = "", cells=None) -> dict:
    book, page, target_path, _ = _excel(workspace, path, sheet, write=False)
    changed = 0
    for item in cells or []:
        cell = str(item.get("cell") or "").strip().upper()
        if not cell:
            continue
        if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,5}", cell):
            raise OfficeError(f"'{cell}' is not a cell, for example B4.")
        page[cell] = item.get("value", "")
        changed += 1
    if not changed:
        raise OfficeError("Give at least one cell to update, for example B4.")
    book.save(str(target_path))
    return {"path": str(target_path), "detail": f"Updated {changed} cell(s) in "
                                                f"{target_path.name}."}


# ------------------------------------------------------------------ database
def _quote(name: str) -> str:
    """A safe column or table name (no SQL can hide inside it)."""
    text = str(name or "").strip()
    if not _IDENT.match(text):
        raise OfficeError(f"'{text}' is not a table or column name. Use letters, numbers "
                          f"and underscores.")
    return f'"{text}"'


def _db_file(workspace, relative: str) -> Path:
    name = _clean(relative or DEFAULT_DB)
    if not name.lower().endswith((".db", ".sqlite", ".sqlite3")):
        name += ".db"
    if workspace is not None:
        base = Path(workspace.path)
        path = (base / name).resolve()
        if not path.is_relative_to(base.resolve()):
            raise OfficeError("The database must stay inside the project folder.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    path = Path.home() / "Documents" / "OfficeMind" / "AI files" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _where(where) -> tuple[str, list]:
    parts, values = [], []
    for item in where or []:
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        parts.append(f"{_quote(key)} = ?")
        values.append(item.get("value", ""))
    return (" WHERE " + " AND ".join(parts)) if parts else "", values


def _table_exists(conn, table: str) -> bool:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                       (table,)).fetchone()
    return row is not None


_SERVER_ENGINES = ("PostgreSQL", "MySQL")


def _address_file(address: str) -> str:
    """The file name of a local address, with or without ``sqlite://`` in front."""
    text = str(address or "").strip()
    if text.lower().startswith(("sqlite://", "sqlite3://")):
        from .approval_table import split_url
        return str(split_url(text).get("file") or text)
    return text or DEFAULT_DB


def _sql_type(kind: str) -> str:
    """The column type for a column a person added by hand."""
    return {"Number": "REAL", "Yes/No": "INTEGER"}.get(str(kind or ""), "TEXT")


def _server_quote(engine: str, name: str) -> str:
    """A safe table or column name, quoted the way the server expects."""
    text = str(name or "").strip()
    if not _IDENT.match(text):
        raise OfficeError(f"'{text}' is not a table or column name. Use letters, numbers "
                          f"and underscores.")
    return f"`{text}`" if engine == "MySQL" else f'"{text}"'


def _server_open(engine: str, address: str):
    """Open an online PostgreSQL or MySQL connection from the pasted address."""
    from .approval_table import ApprovalTableConfig, ApprovalTableError, _connect

    cfg = ApprovalTableConfig(engine=engine, connection=address or "")
    problems = cfg.problems()
    if problems:
        raise OfficeError(" ".join(problems))
    try:
        return _connect(cfg)
    except ApprovalTableError as exc:
        raise OfficeError(str(exc)) from None


def _server_where(engine: str, where) -> tuple[str, list]:
    parts, values = [], []
    for item in where or []:
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        parts.append(f"{_server_quote(engine, key)} = %s")
        values.append(item.get("value", ""))
    return (" WHERE " + " AND ".join(parts)) if parts else "", values


def _server_run(engine: str, address: str, operation: str, table: str = "", fields=None,
                where=None, limit: int = 100, sql: str = "", params=None,
                allow_all: bool = False, columns=None, create_mode: str = "") -> dict:
    """The same row work, on an online PostgreSQL or MySQL server."""
    connection = _server_open(engine, address)
    quoted = _server_quote(engine, table) if str(table or "").strip() else ""
    try:
        cursor = connection.cursor()
        op = str(operation or "Read rows")
        if op == "Custom SQL":
            text = str(sql or "").strip()
            if not text:
                raise OfficeError("Write the SQL to run.")
            values = [item.get("value", "") for item in (params or [])]
            cursor.execute(text, values)
            names = [d[0] for d in cursor.description] if cursor.description else []
            rows = [dict(zip(names, row)) for row in cursor.fetchall()][:MAX_ROWS]
            connection.commit()
            return {"path": address, "rows": rows,
                    "detail": f"{cursor.rowcount if cursor.rowcount >= 0 else len(rows)} "
                              f"row(s) affected."}
        if not quoted:
            raise OfficeError("Enter the table name.")
        data = {str(i.get("key") or "").strip(): i.get("value", "")
                for i in fields or [] if str(i.get("key") or "").strip()}
        if op == "Read rows":
            clause, values = _server_where(engine, where)
            try:
                most = max(1, min(MAX_ROWS, int(limit or 100)))
            except (TypeError, ValueError):
                most = 100
            cursor.execute(f"SELECT * FROM {quoted}{clause} LIMIT %s", values + [most])
            names = [d[0] for d in cursor.description] if cursor.description else []
            rows = [dict(zip(names, row)) for row in cursor.fetchall()]
            return {"path": address, "rows": rows,
                    "detail": f"Read {len(rows)} row(s) from {table}."}
        if op == "Insert row":
            if not data:
                raise OfficeError("Add at least one column and value to insert.")
            made = [c for c in (columns or []) if str(c.get("name") or "").strip()]
            if made:
                definition = ", ".join(
                    f"{_server_quote(engine, c.get('name'))} {_sql_type(c.get('type'))}"
                    for c in made)
            else:
                definition = ", ".join(
                    f"{_server_quote(engine, key)} TEXT" for key in data)
            cursor.execute(f"CREATE TABLE IF NOT EXISTS {quoted} ({definition})")
            names = ", ".join(_server_quote(engine, key) for key in data)
            marks = ", ".join("%s" for _ in data)
            cursor.execute(f"INSERT INTO {quoted} ({names}) VALUES ({marks})", list(data.values()))
            connection.commit()
            return {"path": address, "detail": f"Added a row to {table}."}
        if op in ("Update rows", "Delete rows"):
            clause, values = _server_where(engine, where)
            if not clause and not allow_all:
                raise OfficeError("Add a condition so the step changes only the rows it "
                                  "should, or tick 'Change every row'.")
            if op == "Update rows":
                if not data:
                    raise OfficeError("Add at least one column and its new value.")
                sets = ", ".join(f"{_server_quote(engine, key)} = %s" for key in data)
                cursor.execute(f"UPDATE {quoted} SET {sets}{clause}",
                               list(data.values()) + values)
            else:
                cursor.execute(f"DELETE FROM {quoted}{clause}", values)
            changed = cursor.rowcount
            connection.commit()
            return {"path": address,
                    "detail": (f"Updated {changed} row(s) in {table}." if op == "Update rows"
                               else f"Deleted {changed} row(s) from {table}.")}
        raise OfficeError(f"'{op}' is not a database action.")
    finally:
        connection.close()


def db_run(workspace, relative: str = "", operation: str = "Read rows", table: str = "",
           fields=None, where=None, limit: int = 100, sql: str = "", params=None,
           allow_all: bool = False, engine: str = "SQLite", connection: str = "",
           columns=None, create_mode: str = "AI makes the table") -> dict:
    """Run one database action, on a local file or on an online server."""
    engine = str(engine or "SQLite")
    address = str(connection or relative or "").strip()
    if engine in _SERVER_ENGINES:
        return _server_run(engine, address, operation, table=table, fields=fields,
                           where=where, limit=limit, sql=sql, params=params,
                           allow_all=allow_all, columns=columns, create_mode=create_mode)
    path = _db_file(workspace, _address_file(address) if address else DEFAULT_DB)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        op = str(operation or "Read rows")
        if op == "Custom SQL":
            text = str(sql or "").strip()
            if not text:
                raise OfficeError("Write the SQL to run.")
            values = [item.get("value", "") for item in (params or [])]
            cursor = conn.execute(text, values)
            rows = [dict(row) for row in cursor.fetchall()][:MAX_ROWS]
            conn.commit()
            return {"path": str(path), "rows": rows,
                    "detail": f"{cursor.rowcount if cursor.rowcount >= 0 else len(rows)} "
                              f"row(s) affected."}
        name = str(table or "").strip()
        if not name:
            raise OfficeError("Enter the table name.")
        quoted = _quote(name)
        if op == "Read rows":
            clause, values = _where(where)
            cursor = conn.execute(f"SELECT * FROM {quoted}{clause} LIMIT ?",
                                  values + [max(1, min(MAX_ROWS, int(limit or 100)))])
            rows = [dict(row) for row in cursor.fetchall()]
            return {"path": str(path), "rows": rows,
                    "detail": f"Read {len(rows)} row(s) from {name}."}
        if op == "Insert row":
            data = {str(i.get("key") or "").strip(): i.get("value", "")
                    for i in (fields or []) if str(i.get("key") or "").strip()}
            if not data:
                raise OfficeError("Add at least one column and value to insert.")
            created = False
            if not _table_exists(conn, name):
                made = [c for c in (columns or []) if str(c.get("name") or "").strip()]
                if made:
                    definition = ", ".join(
                        f"{_quote(c.get('name'))} {_sql_type(c.get('type'))}" for c in made)
                else:
                    definition = ", ".join(f"{_quote(k)} TEXT" for k in data)
                conn.execute(f"CREATE TABLE {quoted} ({definition})")
                created = True
            columns = ", ".join(_quote(k) for k in data)
            marks = ", ".join("?" for _ in data)
            conn.execute(f"INSERT INTO {quoted} ({columns}) VALUES ({marks})",
                         list(data.values()))
            conn.commit()
            return {"path": str(path), "created_table": created,
                    "detail": f"Added a row to {name}" + (" (new table)" if created else "") + "."}
        if op in ("Update rows", "Delete rows"):
            clause, values = _where(where)
            if not clause and not allow_all:
                raise OfficeError(f"Add a condition so the step changes only the rows it "
                                  f"should, or tick 'Change every row'.")
            if op == "Update rows":
                data = {str(i.get("key") or "").strip(): i.get("value", "")
                        for i in (fields or []) if str(i.get("key") or "").strip()}
                if not data:
                    raise OfficeError("Add at least one column and its new value.")
                sets = ", ".join(f"{_quote(k)} = ?" for k in data)
                conn.execute(f"UPDATE {quoted} SET {sets}{clause}",
                             list(data.values()) + values)
            else:
                conn.execute(f"DELETE FROM {quoted}{clause}", values)
            changed = conn.total_changes
            conn.commit()
            return {"path": str(path),
                    "detail": (f"Updated {changed} row(s) in {name}." if op == "Update rows"
                               else f"Deleted {changed} row(s) from {name}.")}
        raise OfficeError(f"'{op}' is not a database action.")
    except sqlite3.Error as exc:
        raise OfficeError(f"The database said: {exc}") from None
    finally:
        conn.close()


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


__all__ = ["DATA_FOLDER", "DEFAULT_DB", "DOC_FOLDER", "OfficeError", "copy_file", "db_run",
           "ensure_run_folders",
           "excel_append", "excel_create", "excel_read", "excel_update", "folder", "pdf_add_page",
           "pdf_create", "pdf_read", "target", "word_create", "word_read", "word_replace"]
