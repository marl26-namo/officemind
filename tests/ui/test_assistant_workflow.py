"""The AI Assistant tab builds a workflow inside the chat; there is no extra window."""
import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from app.services import workflow_ai
from app.services.ai import AIError
from app.ui.pages.assistant import ActivityCard, AssistantPage
from app.ui.widgets import IconButton

AGENTS = [{"id": "ag_sec", "name": "Secretary Agent", "position": "Secretary",
           "employee": "Tiya", "employee_id": "e1", "ai_provider_id": ""},
          {"id": "ag_boss", "name": "Director Agent", "position": "Director",
           "employee": "Mary", "employee_id": "e2", "ai_provider_id": "p1"}]

QUESTIONS = {"ready": False, "questions": [{"key": "who", "question": "Who approves?"}]}
PLAN = {"ready": True, "name": "Leave request", "trigger": "manual",
        "steps": [{"type": "manual", "name": "Start"},
                  {"type": "approval", "name": "Director approves",
                   "config": {"approvers": ["ag_boss"]}}],
        "links": [{"from": 0, "to": 1}]}


class AssistantWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = AssistantPage()
        self.page._reset_for_chat("workflow")
        self.page._agent_rows = list(AGENTS)
        self.addCleanup(self.page.deleteLater)

    def _assistant(self, *replies):
        queue = list(replies)
        return workflow_ai.WorkflowAssistant(
            "p1", agents=AGENTS, ask=lambda *a, **k: queue.pop(0),
            on_event=self.page.activity.emit)

    def test_one_sentence_plans_and_saves_the_flow(self):
        self.page._flow_assistant = self._assistant(json.dumps(PLAN))
        self.page._workflow_send("Create a secretary workflow")
        self.page.wait_for_workflow()
        self.assertEqual(self.page._answer_fields, [])       # nothing is asked of the person
        flow = self.page._flow_assistant.flow
        self.assertIsNotNone(flow)
        self.assertEqual(len(flow["nodes"]), 3)              # start, the agent, the approval
        self.assertEqual(flow["links"]["agent_id"], "ag_sec")   # picked by the AI's role fit
        saved = []
        self.page.flow_ready.connect(saved.append)
        self.page._open_ready_flow()
        self.assertEqual(saved, [flow])

    def test_a_sentence_that_names_documents_still_builds_the_workflow(self):
        # "Prepare documents" is a step, not the result: the app must build the .flow file.
        self.page._flow_assistant = self._assistant(json.dumps(PLAN))
        self.page.input.setText(
            "create secretary workflow for daily work like read email prepare documents "
            "send email to the secretary for approval another send the email to director")
        self.page.send()
        self.page.wait_for_workflow()
        self.assertIsNotNone(self.page._ready_flow)
        self.assertIsNone(self.page._worker)

    def test_the_chat_is_saved_and_can_be_opened_again(self):
        self.page._flow_assistant = self._assistant(json.dumps(PLAN))
        self.page._workflow_send("Create a secretary workflow")
        self.page.wait_for_workflow()
        chats = self.page.store.list()
        self.assertEqual(len(chats), 1)
        self.assertEqual(chats[0]["mode"], "workflow")
        saved = self.page.store.get(chats[0]["id"])
        self.assertEqual(saved["messages"][0]["text"], "Create a secretary workflow")
        self.assertIn("Workflow ready", saved["messages"][-1]["text"])
        # A second chat starts empty; the first one is still in the list.
        self.page.new_chat()
        self.page._remember("user", "Summarise today")
        self.assertEqual(len(self.page.store.list()), 2)
        self.page._open_chat(chats[0]["id"])
        self.assertEqual(self.page.chat_id, chats[0]["id"])

    def test_the_ai_shows_what_it_is_doing(self):
        self.page._flow_assistant = self._assistant(json.dumps(PLAN))
        self.page._workflow_send("Create a secretary workflow")
        self.page.wait_for_workflow()
        card = self.page.findChild(ActivityCard)
        self.assertIsNotNone(card)
        self.assertEqual(card.title.text(), "Done")
        self.assertTrue(any("agent files" in text.lower() for text in card._texts))
        self.assertTrue(any("Workflow ready" in text for text in card._texts))

    def test_no_agent_offers_the_agents_page(self):
        page = AssistantPage()
        self.addCleanup(page.deleteLater)
        with patch("app.ui.pages.assistant.org_agents", return_value=[]):
            page.start_workflow_build()
        self.assertEqual(page._agent_rows, [])
        self.assertIn("no agent", page.workflow_note.text().lower())
        page._flow_assistant = workflow_ai.WorkflowAssistant(
            "p1", agents=[], ask=lambda *a, **k: json.dumps(PLAN))
        page._workflow_send("Build a leave workflow")
        page.wait_for_workflow()
        self.assertEqual(page._answer_fields, [])
        requested = []
        page.agents_requested.connect(lambda: requested.append(True))
        button = next(b for b in page.findChildren(IconButton)
                      if b.text() == "Open AI Agents")
        button.click()
        self.assertEqual(requested, [True])

    def test_the_agent_files_are_read_without_a_picker(self):
        # There is no agent selector: the page tells the person what the AI can read.
        self.assertFalse(hasattr(self.page, "agent_choice"))
        with patch("app.ui.pages.assistant.org_agents", return_value=AGENTS):
            self.page._refresh_agents()
        self.assertIn("Secretary Agent", self.page.workflow_note.text())
        self.assertIn("Tiya", self.page.workflow_note.text())

    def test_a_provider_error_is_shown_in_the_chat(self):
        def boom(*a, **k):
            raise AIError("Fake AI returned HTTP 401: bad key")
        self.page._flow_assistant = workflow_ai.WorkflowAssistant("p1", agents=AGENTS, ask=boom)
        self.page._workflow_send("Build something")
        self.page.wait_for_workflow()
        texts = [w.text() for w in self.page.findChildren(QLabel)]
        self.assertTrue(any("401" in text for text in texts))
        self.assertIsNone(self.page._ready_flow)

    def test_new_chat_leaves_workflow_mode(self):
        self.page.start_workflow_build()
        self.assertTrue(self.page._workflow_mode)
        self.page.new_chat()
        self.assertFalse(self.page._workflow_mode)
        self.assertTrue(self.page.workflow_bar.isHidden())

    def test_builder_button_opens_the_assistant_tab(self):
        from app.ui.main_window import MainWindow
        window = MainWindow()
        window.show()
        self.addCleanup(window.close)
        window.pages["builder"].ai_build_requested.emit()
        self.application.processEvents()
        self.assertIs(window.stack.currentWidget(), window.pages["assistant"])
        self.assertTrue(window.pages["assistant"]._workflow_mode)
        self.assertFalse(window.pages["assistant"].workflow_bar.isHidden())


if __name__ == "__main__":
    unittest.main()
