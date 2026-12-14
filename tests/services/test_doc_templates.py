"""The project's document templates: PDF, Word, text and encrypted files."""
import json
import tempfile
import unittest
from pathlib import Path

from app.services import doc_templates
from app.services.workspace import seal


class FakeWorkspace:
    """A workspace whose templates folder is a real folder on disk."""

    def __init__(self, root: Path):
        self.path = Path(root)
        self.plain = {}

    def folder(self, name: str) -> Path:
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def read_bytes(self, relative: str) -> bytes:
        return self.plain[relative]


def make_pdf(path: Path, text: str) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    sheet = canvas.Canvas(str(path), pagesize=A4)
    sheet.drawString(72, 760, text)
    sheet.save()


class ReadFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.box = FakeWorkspace(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_text_file_is_read(self):
        (self.box.folder("templates") / "leave.txt").write_text(
            "Leave form\nName:\nDates:\nManager signature:", encoding="utf-8")
        notes = doc_templates.read_folder(self.box)
        self.assertEqual([n["title"] for n in notes], ["leave.txt"])
        self.assertIn("Manager signature", notes[0]["snippet"])

    def test_a_pdf_template_is_read(self):
        make_pdf(self.box.folder("templates") / "form.pdf", "Expense approval form")
        notes = doc_templates.read_folder(self.box)
        self.assertEqual(len(notes), 1)
        self.assertIn("Expense approval", notes[0]["snippet"])

    def test_an_encrypted_workspace_file_is_read(self):
        root = self.box.folder("templates")
        data = seal(b"k" * 32, b"Overtime needs the director's signature.",
                    "file:templates/overtime.txt")
        (root / "overtime.txt").write_text(json.dumps(data), encoding="utf-8")
        self.box.plain["templates/overtime.txt"] = b"Overtime needs the director's signature."
        notes = doc_templates.read_folder(self.box)
        self.assertEqual(len(notes), 1)
        self.assertIn("director's signature", notes[0]["snippet"])

    def test_a_missing_folder_gives_no_notes_and_no_error(self):
        notes = doc_templates.read_folder(FakeWorkspace(Path(self.tmp.name) / "nothing"))
        self.assertEqual(notes, [])
        self.assertEqual(doc_templates.listed(FakeWorkspace(Path(self.tmp.name) / "nothing")),
                         [])

    def test_a_damaged_file_is_skipped(self):
        (self.box.folder("templates") / "broken.pdf").write_bytes(b"not a pdf")
        (self.box.folder("templates") / "good.md").write_text("Steps: ask, check, sign.",
                                                              encoding="utf-8")
        notes = doc_templates.read_folder(self.box)
        self.assertEqual([n["title"] for n in notes], ["good.md"])

    def test_the_brief_tells_the_ai_what_to_do_with_the_templates(self):
        text = doc_templates.brief([{"title": "Leave form.pdf",
                                     "snippet": "The manager signs it."}])
        self.assertIn("approval order", text)
        self.assertIn("The manager signs it.", text)
        self.assertEqual(doc_templates.brief([]), "")

    def test_the_list_holds_reader_file_names(self):
        root = self.box.folder("templates")
        (root / "a.txt").write_text("one", encoding="utf-8")
        (root / "b.png").write_bytes(b"not supported")
        self.assertEqual(doc_templates.listed(self.box), ["a.txt"])


if __name__ == "__main__":
    unittest.main()
