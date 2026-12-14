"""Tools the AI may use: off by default, saved in the project, files stay inside it."""
import sys
import tempfile
import unittest
from pathlib import Path

from app.services.ai_tools import DEFAULTS, KEYS, TOOLS, Toolbox, describe, prompt_block
from app.services.workspace import Workspace



def workspace() -> Workspace:
    return Workspace.create(tempfile.mkdtemp(), "Acme", "correct horse battery 9!")


class State(unittest.TestCase):
    def test_every_tool_is_off_until_it_is_turned_on(self):
        box = Toolbox(workspace())
        self.assertEqual(box.states(), DEFAULTS)
        self.assertEqual(box.enabled_keys(), [])
        self.assertEqual([t["key"] for t in TOOLS], list(KEYS))

    def test_a_switch_is_saved_in_the_project(self):
        ws = workspace()
        box = Toolbox(ws)
        box.set_on("word", True)
        self.assertTrue(Toolbox(ws).is_on("word"))
        self.assertEqual([t["key"] for t in Toolbox(ws).enabled()], ["word"])
        box.set_on("word", False)
        self.assertFalse(Toolbox(ws).is_on("word"))

    def test_an_unknown_tool_is_refused(self):
        with self.assertRaises(ValueError):
            Toolbox(workspace()).set_on("teleport", True)

    def test_a_tool_that_is_off_does_nothing(self):
        box = Toolbox(workspace())
        result = box.run("edit_files", {"path": "a.txt", "content": "hi"})
        self.assertFalse(result["ok"])
        self.assertIn("Connect", result["detail"])
        self.assertEqual(list(box.folder().glob("a.txt")), [])

    def test_the_prompt_names_only_the_tools_that_are_on(self):
        text = prompt_block([t for t in TOOLS if t["key"] == "excel"])
        self.assertIn('"excel"', text)
        self.assertNotIn('"word"', text)


class Files(unittest.TestCase):
    def setUp(self):
        self.ws = workspace()
        self.box = Toolbox(self.ws)
        for key in KEYS:
            self.box.set_on(key, True)

    def test_a_text_file_is_written_and_read(self):
        made = self.box.run("edit_files", {"path": "notes.txt", "content": "one"})
        self.assertTrue(made["ok"], made)
        self.assertTrue(Path(made["path"]).is_file())
        self.assertEqual(made["path"], str(self.box.path_for("notes.txt")))
        self.box.run("edit_files", {"path": "notes.txt", "content": " two", "mode": "append"})
        read = self.box.run("edit_files", {"path": "notes.txt", "mode": "read"})
        self.assertEqual(read["detail"], "one two")

    def test_a_file_cannot_leave_the_documents_folder(self):
        result = self.box.run("edit_files", {"path": "../../escape.txt", "content": "x"})
        self.assertFalse(result["ok"])
        self.assertIn("documents folder", result["detail"])

    def test_a_command_runs_in_the_documents_folder(self):
        result = self.box.run("run_commands",
                              {"command": f'"{sys.executable}" -c "print(6*7)"'})
        self.assertTrue(result["ok"], result)
        self.assertIn("42", result["detail"])

    def test_a_failing_command_is_reported(self):
        result = self.box.run("run_commands", {"command": f'"{sys.executable}" -c "raise SystemExit(3)"'})
        self.assertFalse(result["ok"])
        self.assertIn("exit code 3", result["detail"])


class Documents(unittest.TestCase):
    def setUp(self):
        self.box = Toolbox(workspace())
        for key in KEYS:
            self.box.set_on(key, True)

    def test_a_word_document_is_made(self):
        result = self.box.run("word", {
            "path": "report", "title": "Report", "paragraphs": ["First line."],
            "table": {"headers": ["Name", "Total"], "rows": [["Ada", "5"]]}})
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["path"].endswith("report.docx"))
        from docx import Document
        doc = Document(result["path"])
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Report", text)
        self.assertIn("Ada", [c.text for c in doc.tables[0].rows[1].cells])

    def test_a_pdf_is_made(self):
        result = self.box.run("pdf", {"path": "report.pdf", "title": "Report",
                                      "paragraphs": ["First line."]})
        self.assertTrue(result["ok"], result)
        data = Path(result["path"]).read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))

    def test_an_excel_sheet_is_made(self):
        result = self.box.run("excel", {"path": "sheet.xlsx", "headers": ["Name"],
                                        "rows": [["Ada"], ["Grace"]]})
        self.assertTrue(result["ok"], result)
        from openpyxl import load_workbook
        sheet = load_workbook(result["path"]).active
        self.assertEqual([c.value for c in sheet["A"]], ["Name", "Ada", "Grace"])


class AppActions(unittest.TestCase):
    def test_a_project_without_connections_offers_no_app_tool(self):
        self.assertEqual(Toolbox(workspace()).app_choices(), [])

    def test_a_saved_connection_becomes_an_app_tool(self):
        from app.services.connections import ConnectionStore
        ws = workspace()
        ConnectionStore(ws).save("Sheets", "MCP server",
                                 {"connection": "Server URL", "auth": "None",
                                  "url": "https://mcp.example.test/v1"})
        choices = Toolbox(ws).app_choices()
        found = [c for c in choices if c["app"] == "mcp_client"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["connection"], "Sheets")
        self.assertIn("list_tools", [a["key"] for a in found[0]["actions"]])

    def test_an_unknown_app_is_refused(self):
        result = Toolbox(workspace()).run_app("nope", "run")
        self.assertFalse(result["ok"])
        self.assertIn("No saved connection", result["detail"])

    def test_a_known_connection_calls_its_action(self):
        from types import SimpleNamespace
        from app.services.connections import ConnectionStore
        ws = workspace()
        ConnectionStore(ws).save("Sheets", "MCP server",
                                 {"connection": "Server URL", "auth": "None",
                                  "url": "https://mcp.example.test/v1"})

        class FakeExecutor:
            def __init__(self):
                self.calls = []

            def run(self, key, action, inputs, credentials=None):
                self.calls.append((key, action, inputs, credentials))
                return SimpleNamespace(data={"names": ["get_values"]})

        fake = FakeExecutor()
        result = Toolbox(ws).run_app("mcp_client", "list_tools", {}, executor=fake)
        self.assertTrue(result["ok"], result)
        self.assertEqual(fake.calls[0][0], "mcp_client")
        self.assertEqual(fake.calls[0][1], "list_tools")
        self.assertEqual(fake.calls[0][3]["url"], "https://mcp.example.test/v1")

    def test_an_unknown_action_is_refused_before_the_call(self):
        from app.services.connections import ConnectionStore
        ws = workspace()
        ConnectionStore(ws).save("Sheets", "MCP server",
                                 {"connection": "Server URL", "auth": "None",
                                  "url": "https://mcp.example.test/v1"})
        result = Toolbox(ws).run_app("mcp_client", "explode", {})
        self.assertFalse(result["ok"])
        self.assertIn("not an action", result["detail"])


class Words(unittest.TestCase):
    def test_a_person_reads_one_short_line(self):
        self.assertEqual(describe({"ok": True, "detail": "Saved report.docx.", "path": ""}),
                         "Saved report.docx.")
        self.assertTrue(describe({"ok": False, "detail": "exit code 1\nbad", "path": ""})
                        .startswith("Failed: "))


if __name__ == "__main__":
    unittest.main()
