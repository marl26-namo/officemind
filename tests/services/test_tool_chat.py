"""The chat explains answer-or-tool: the AI may use the tools that are turned on."""
import json
import tempfile
import unittest
from pathlib import Path

from app.services.ai_tools import KEYS, Toolbox
from app.services.tool_chat import ToolChat, read_action
from app.services.workspace import Workspace


def make_box(**on) -> Toolbox:
    box = Toolbox(Workspace.create(tempfile.mkdtemp(), "Acme", "correct horse battery 9!"))
    for key, value in on.items():
        box.set_on(key, value)
    return box


class Reading(unittest.TestCase):
    def test_a_plain_answer(self):
        self.assertEqual(read_action('{"reply": "Hello"}')["reply"], "Hello")
        action = read_action('```json\n{"reply": "Hi"}\n```')
        self.assertEqual((action["tool"], action["reply"]), ("", "Hi"))

    def test_a_tool_call(self):
        action = read_action(json.dumps({"tool": "excel", "arguments": {"path": "a.xlsx"}}))
        self.assertEqual(action["tool"], "excel")
        self.assertEqual(action["arguments"], {"path": "a.xlsx"})

    def test_prose_is_kept_as_the_answer(self):
        self.assertEqual(read_action("I cannot do that.")["reply"], "I cannot do that.")


class Conversation(unittest.TestCase):
    def test_the_ai_uses_a_tool_then_answers(self):
        box = make_box(edit_files=True)
        replies = [json.dumps({"tool": "edit_files",
                               "arguments": {"path": "plan.txt", "content": "Step one"}}),
                   json.dumps({"reply": "I saved plan.txt in the documents folder."})]
        asked = []

        def fake_ask(provider_id, prompt, system=""):
            asked.append((prompt, system))
            return replies.pop(0)

        chat = ToolChat("ai_1", box, ask=fake_ask)
        result = chat.send("Write a plan into a file")
        self.assertEqual(result["reply"], "I saved plan.txt in the documents folder.")
        self.assertEqual(len(result["steps"]), 1)
        self.assertTrue(result["steps"][0]["ok"])
        self.assertEqual((box.folder() / "plan.txt").read_text(encoding="utf-8"), "Step one")
        self.assertIn('"edit_files"', asked[0][1])              # the tool is described
        self.assertIn("Result of edit_files", asked[1][0])      # the AI reads what happened
        self.assertIn("Create and edit files: Saved plan.txt",
                      chat.actions_text(result["steps"]))

    def test_a_tool_that_is_off_is_refused(self):
        box = make_box()                                        # every tool off
        replies = [json.dumps({"tool": "edit_files",
                               "arguments": {"path": "x.txt", "content": "x"}}),
                   json.dumps({"reply": "Files are off."})]
        chat = ToolChat("ai_1", box, ask=lambda *a, **k: replies.pop(0))
        result = chat.send("Make a file")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("Connect → Tools", result["steps"][0]["detail"])
        self.assertEqual(list(Path(box.folder()).glob("x.txt")), [])

    def test_no_tools_says_so_in_the_prompt(self):
        chat = ToolChat("ai_1", make_box(), ask=lambda *a, **k: '{"reply": "Hello"}')
        self.assertIn("No tool is turned on", chat.system())
        self.assertEqual(chat.send("Hello")["reply"], "Hello")

    def test_saved_apps_are_offered_and_called(self):
        from app.services.connections import ConnectionStore
        box = make_box()                                          # every local tool off
        ConnectionStore(box.workspace).save(
            "Sheets", "MCP server",
            {"connection": "Server URL", "auth": "None",
             "url": "https://mcp.example.test/v1"})
        calls = []

        def fake_run_app(app, action, inputs=None, connection=""):
            calls.append((app, action, inputs, connection))
            return {"ok": True, "path": "", "detail": "2 tools: a, b"}

        box.run_app = fake_run_app
        replies = [json.dumps({"tool": "app", "arguments": {
            "app": "mcp_client", "connection": "Sheets", "action": "list_tools",
            "inputs": {}}}), json.dumps({"reply": "The server offers two tools."})]
        chat = ToolChat("ai_1", box, ask=lambda *a, **k: replies.pop(0))
        self.assertIn('"app"', chat.system())
        self.assertIn("Sheets", chat.system())
        result = chat.send("What tools does my MCP server offer?")
        self.assertEqual(result["reply"], "The server offers two tools.")
        self.assertTrue(result["steps"][0]["ok"])
        self.assertEqual(calls, [("mcp_client", "list_tools", {}, "Sheets")])

    def test_it_stops_after_the_last_step(self):
        box = make_box(edit_files=True)
        chat = ToolChat("ai_1", box, limit=2, ask=lambda *a, **k: json.dumps(
            {"tool": "edit_files", "arguments": {"path": "a.txt", "content": "x"}}))
        result = chat.send("Loop please")
        self.assertEqual(len(result["steps"]), 2)
        self.assertIn("did not finish", result["reply"])
        self.assertEqual(box.states(), {key: key == "edit_files" for key in KEYS})


if __name__ == "__main__":
    unittest.main()
