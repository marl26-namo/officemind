"""The AI workflow builder: reading its answer, making real nodes, asking questions."""
import json
import tempfile
import unittest

from app.services import flows, workflow_ai
from app.services.flow_library import FlowLibrary
from app.services.workspace import Workspace

AGENTS = [{"id": "ag_sec", "name": "Secretary Agent", "position": "Secretary",
           "employee": "Tiya", "email": "tiya@acme.test"},
          {"id": "ag_boss", "name": "Director Agent", "position": "Director",
           "employee": "Mary", "email": "mary@acme.test"}]


def plan(**over):
    data = {"ready": True, "name": "Leave request", "trigger": "manual",
            "steps": [{"type": "manual", "name": "Start"},
                      {"type": "agent", "name": "Read the email", "config": {"agent_id": "Tiya"}},
                      {"type": "approval", "name": "Director approves",
                       "config": {"approvers": ["Mary"]}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2}]}
    data.update(over)
    return data


class Answers(unittest.TestCase):
    def test_json_is_found_inside_a_fence(self):
        self.assertEqual(workflow_ai.extract_json('```json\n{"ready": false}\n```')["ready"], False)
        self.assertEqual(workflow_ai.extract_json('Here you are: {"ready": false} done')["ready"], False)
        with self.assertRaises(workflow_ai.WorkflowAIError):
            workflow_ai.extract_json("I cannot help with that.")

    def test_questions_accept_text_and_objects(self):
        read = workflow_ai.read_answer(json.dumps({"ready": False, "questions": [
            "Who approves?", {"key": "system", "question": "Which system?"}]}))
        self.assertFalse(read["ready"])
        self.assertEqual([q["key"] for q in read["questions"]], ["q1", "system"])

    def test_an_answer_without_steps_is_rejected(self):
        with self.assertRaises(workflow_ai.WorkflowAIError):
            workflow_ai.read_answer('{"ready": true}')


class PlanToFlow(unittest.TestCase):
    def test_nodes_links_and_settings(self):
        flow = workflow_ai.plan_to_flow(plan(), agents=AGENTS, organisation_id="org_1")
        self.assertEqual(flows.FLOW_FORMAT, flow["format"])
        self.assertEqual([n["type"] for n in flow["nodes"]],
                         ["manual", "ai_agent", "approval"])
        self.assertTrue(flow["nodes"][0]["trigger"])
        self.assertEqual([e["from"] for e in flow["edges"]], ["n_01", "n_02"])
        # The AI named people; the ids of this project are stored.
        self.assertEqual(flow["nodes"][1]["config"]["agent_id"], "ag_sec")
        self.assertEqual(flow["nodes"][2]["config"]["approvers"], ["ag_boss"])
        # Settings the AI did not mention keep their defaults.
        self.assertEqual(flow["nodes"][2]["config"]["timeout_hours"], 24)
        self.assertEqual(len({n["x"] for n in flow["nodes"]}), 3)      # one step per column
        self.assertEqual(flow["links"]["organisation_id"], "org_1")

    def test_a_branch_uses_the_second_port(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Branch", "steps": [
                {"type": "manual"}, {"type": "if", "config": {"rules": [
                    {"left": "{{amount}}", "op": "greater than", "right": "1000"}]}},
                {"type": "approval", "config": {"approvers": ["ag_boss"]}},
                {"type": "http", "config": {"url": "https://example.test/note"}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2},
                      {"from": 1, "to": 3, "port": 1}]}, agents=AGENTS)
        ports = {(e["from"], e["to"]): e["port"] for e in flow["edges"]}
        self.assertEqual(ports[("n_02", "n_04")], 1)
        self.assertEqual(ports[("n_02", "n_03")], 0)

    def test_a_common_name_is_understood(self):
        self.assertEqual(workflow_ai.node_key("agent"), "ai_agent")
        self.assertEqual(workflow_ai.node_key("AI Agent"), "ai_agent")
        self.assertEqual(workflow_ai.node_key("Wait for approval"), "approval")
        self.assertEqual(workflow_ai.node_key("approval"), "approval")
        self.assertEqual(workflow_ai.node_key("teleport"), "")

    def test_a_plain_step_becomes_a_task_node_when_no_ai_agent_runs_it(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Daily brief", "steps": [
                {"type": "manual"},
                {"type": "step", "name": "Check the calendar",
                 "config": {"instruction": "Check the calendar for today's meetings"}}],
            "links": [{"from": 0, "to": 1}]})
        self.assertEqual(flow["nodes"][1]["type"], "task")
        self.assertEqual(flow["nodes"][1]["config"]["instruction"],
                         "Check the calendar for today's meetings")

    def test_a_plain_step_becomes_an_ai_routine_not_a_node(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Daily brief", "steps": [
                {"type": "manual"},
                {"type": "step", "name": "Check the calendar",
                 "config": {"instruction": "Check the calendar for today's meetings"}}],
            "links": [{"from": 0, "to": 1}]},
            agent_id="ag_sec", agents=AGENTS, agent={"name": "Secretary Agent"})
        self.assertEqual([n["type"] for n in flow["nodes"]], ["manual", "ai_agent"])
        config = flow["nodes"][1]["config"]
        self.assertEqual([s["text"] for s in config["routines"][0]["steps"]],
                         ["Check the calendar for today's meetings"])
        self.assertIn("Check the calendar for today's meetings", config["instruction"])
        self.assertTrue(config["use_tools"])
        self.assertEqual([(e["from"], e["to"]) for e in flow["edges"]],
                         [("n_01", "n_agent")])

    def test_a_system_with_no_node_becomes_an_ai_routine(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Records", "steps": [
                {"type": "manual"},
                {"type": "teleport", "name": "Beam the file to the archive"}],
            "links": [{"from": 0, "to": 1}]},
            agent_id="ag_sec", agents=AGENTS)
        self.assertEqual([n["type"] for n in flow["nodes"]], ["manual", "ai_agent"])
        steps = flow["nodes"][1]["config"]["routines"][0]["steps"]
        self.assertEqual(steps[0]["text"], "Beam the file to the archive")

    def test_a_routine_step_between_two_nodes_keeps_the_chain_joined(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Mail day", "steps": [
                {"type": "manual"},
                {"type": "mailbox", "name": "Read mail"},
                {"type": "task", "name": "Print the letters"},
                {"type": "http", "name": "Tell Slack",
                 "config": {"url": "https://hooks.slack.test/x"}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2},
                      {"from": 2, "to": 3}]},
            agent_id="ag_sec", agents=AGENTS)
        self.assertEqual([n["type"] for n in flow["nodes"]],
                         ["manual", "ai_agent", "email_read", "http"])
        joined = [(e["from"], e["to"]) for e in flow["edges"]]
        self.assertIn(("n_agent", "n_02"), joined)
        self.assertIn(("n_02", "n_04"), joined)        # the chain jumps over the routine step

    def test_a_plain_step_name_is_understood(self):
        self.assertEqual(workflow_ai.node_key("step"), "task")
        self.assertEqual(workflow_ai.node_key("Task"), "task")
        self.assertEqual(workflow_ai.node_key("to do"), "task")

    def test_the_agent_is_added_at_the_start_when_the_plan_has_none(self):
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Wrap up", "steps": [
                {"type": "manual"}, {"type": "task",
                                     "config": {"instruction": "Back up the files"}}],
            "links": [{"from": 0, "to": 1}]},
            agent_id="ag_sec", agents=AGENTS, agent={"name": "Secretary Agent"})
        self.assertEqual([n["type"] for n in flow["nodes"]], ["manual", "ai_agent"])
        self.assertEqual(flow["nodes"][1]["config"]["agent_id"], "ag_sec")
        self.assertEqual(flow["nodes"][1]["config"]["routines"][0]["steps"][0]["text"],
                         "Back up the files")
        self.assertEqual([(e["from"], e["to"]) for e in flow["edges"]],
                         [("n_01", "n_agent")])

    def test_unknown_node_is_reported(self):
        with self.assertRaises(workflow_ai.WorkflowAIError) as caught:
            workflow_ai.plan_to_flow({"ready": True, "steps": [{"type": "ftp_server"}]})
        self.assertIn("ftp_server", str(caught.exception))

    def test_a_flow_without_a_trigger_is_reported(self):
        with self.assertRaises(workflow_ai.WorkflowAIError):
            workflow_ai.plan_to_flow({"ready": True, "steps": [
                {"type": "http", "config": {"url": "https://example.test"}}]})

    def test_an_unknown_approver_is_reported(self):
        with self.assertRaises(workflow_ai.WorkflowAIError):
            workflow_ai.plan_to_flow({"ready": True, "steps": [
                {"type": "manual"}, {"type": "approval",
                                     "config": {"approvers": ["Nobody Here"]}}]}, agents=AGENTS)

    def test_the_made_flow_saves_and_loads_like_any_other(self):
        root = tempfile.mkdtemp()
        ws = Workspace.create(root, "Acme", "correct horse battery 9!")
        library = FlowLibrary(ws)
        flow = workflow_ai.plan_to_flow(plan(), name="Leave request", agents=AGENTS,
                                        organisation_id=ws.id)
        stem = ws.unique_flow_stem(flow["name"])
        library.save(stem, flow)
        loaded = library.load(stem)
        self.assertEqual([n["name"] for n in loaded["nodes"]],
                         ["Start", "Read the email", "Director approves"])
        self.assertEqual(loaded["nodes"][0]["connections"]["out"], [{"port": 0, "to": "n_02"}])


class Conversation(unittest.TestCase):
    def test_one_sentence_builds_the_flow_without_a_question(self):
        asked = []

        def fake_ask(provider_id, prompt, system=""):
            asked.append((provider_id, prompt, system))
            return json.dumps(plan())
        assistant = workflow_ai.WorkflowAssistant("ai_1", agents=AGENTS, ask=fake_ask)
        result = assistant.send("Create a secretary workflow")
        self.assertTrue(result["ready"])
        self.assertEqual(result["questions"], [])
        self.assertEqual(len(result["flow"]["nodes"]), 3)
        self.assertIn("JSON only", asked[0][2])            # the rules go with every turn
        self.assertIn("Never ask a question", asked[0][2])
        self.assertEqual(result["flow"]["links"]["agent_id"], "ag_sec")
        self.assertEqual(result["flow"]["links"]["employee_id"], "")
        self.assertEqual(result["flow"]["links"]["agent"]["name"], "Secretary Agent")

    def test_the_ai_is_pushed_to_plan_when_it_asks_instead(self):
        replies = [json.dumps({"ready": False, "questions": [
            {"key": "q1", "question": "Who approves?"}]}), json.dumps(plan())]
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: replies.pop(0))
        result = assistant.send("Create a secretary workflow")
        self.assertTrue(result["ready"])
        self.assertEqual(result["questions"], [])

    def test_the_ai_chooses_the_agent_that_fits_the_work(self):
        self.assertEqual(workflow_ai.pick_agent("create a secretary workflow", AGENTS), "ag_sec")
        finance = AGENTS + [{"id": "ag_fin", "name": "Money Agent",
                             "position": "Accountant", "employee": "Eve"}]
        self.assertEqual(workflow_ai.pick_agent("a finance workflow for invoices", finance),
                         "ag_fin")
        self.assertEqual(workflow_ai.pick_agent("anything", []), "")

    def test_the_agent_the_ai_names_runs_the_workflow(self):
        answer = {"ready": True, "name": "Leave", "trigger": "manual",
                  "agent_id": "ag_boss",
                  "steps": [{"type": "manual"},
                            {"type": "agent", "name": "Read the request"}],
                  "links": [{"from": 0, "to": 1}]}
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps(answer))
        result = assistant.send("Build a leave workflow")
        self.assertTrue(result["ready"])
        self.assertEqual(result["flow"]["links"]["agent_id"], "ag_boss")
        agent = next(n for n in result["flow"]["nodes"] if n["type"] == "ai_agent")
        self.assertEqual(agent["config"]["agent_id"], "ag_boss")

    def test_the_ai_knows_the_system_and_the_canvas(self):
        prompt = workflow_ai.system_prompt(AGENTS)
        self.assertIn("canvas", prompt)
        self.assertIn("one owner employee", prompt)
        self.assertIn("task", prompt)
        self.assertNotIn("Morning brief", prompt)          # no office example unless it is needed

    def test_the_agent_files_say_who_works_for_whom(self):
        people = AGENTS + [{"id": "ag_fin", "name": "Money Agent", "position": "Accountant",
                            "employee": "Eve", "department": "Finance",
                            "manager": "Mary", "email": "eve@acme.test"}]
        brief = workflow_ai.staff_brief(people)
        self.assertIn("works for Eve", brief)
        self.assertIn("department Finance", brief)
        self.assertIn("employee reports to Mary", brief)
        self.assertIn("senior agent", brief.lower())
        self.assertIn("works for Eve", workflow_ai.system_prompt(people))

    def test_the_person_sees_each_step_while_it_works(self):
        lines = []
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps(plan()),
            on_event=lines.append)
        assistant.send("Create a secretary workflow")
        self.assertTrue(any("agent files" in line.lower() for line in lines))
        self.assertTrue(any("Thinking" in line for line in lines))
        self.assertTrue(any("Agent that runs the workflow" in line for line in lines))
        self.assertTrue(any(line.startswith("Workflow ready") for line in lines))

    def test_a_secretary_routine_gets_the_worked_example(self):
        prompt = workflow_ai.system_prompt(AGENTS, words="Daily Workflow for Secretary")
        self.assertIn("Morning brief", prompt)
        self.assertIn("Email triage", prompt)
        self.assertIn("08:00", prompt)
        self.assertEqual(workflow_ai.routine_hint("buy milk"), "")

    def test_the_agent_role_and_employee_go_to_the_ai(self):
        asked = []

        def fake_ask(provider_id, prompt, system=""):
            asked.append(system)
            return json.dumps(plan())

        assistant = workflow_ai.WorkflowAssistant("ai_1", agents=AGENTS, ask=fake_ask)
        assistant.send("Build a leave workflow", agent_id="ag_sec",
                       agent={"name": "Secretary Agent", "employee": "Tiya",
                              "position": "Secretary"})
        self.assertIn("Secretary Agent", asked[0])
        self.assertIn("Its role is Secretary", asked[0])
        self.assertIn("works for the employee Tiya", asked[0])

    def test_a_workflow_gets_an_agent_without_a_question(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps(plan()))
        first = assistant.send("Build a leave workflow")
        self.assertTrue(first["ready"])
        self.assertEqual(first["questions"], [])
        agent = next(n for n in first["flow"]["nodes"] if n["type"] == "ai_agent")
        self.assertEqual(agent["config"]["agent_id"], "ag_sec")

    def test_a_project_without_agents_is_blocked(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=[], ask=lambda *a, **k: json.dumps(plan()))
        result = assistant.send("Check mail every morning")
        self.assertFalse(result["ready"])
        owner = next(q for q in result["questions"] if q["key"] == "owner_agent")
        self.assertTrue(owner["blocked"] and owner["needs_agent"])
        with self.assertRaises(workflow_ai.WorkflowAIError) as caught:
            assistant.answer({})
        self.assertIn("no agent", str(caught.exception))

    def test_a_mail_setup_problem_is_a_note_not_a_question(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, mail_problems=["Save the SMTP password or app password."],
            ask=lambda *a, **k: json.dumps(plan()))
        result = assistant.send("Send an email to the customer when leave is approved")
        self.assertTrue(result["ready"])
        self.assertEqual(result["questions"], [])
        self.assertIn("mailbox is not set up", result["notes"])
        self.assertIn("Settings → Channels", result["notes"])

    def test_the_approver_is_picked_by_the_app(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps({
                "ready": True, "name": "Leave", "trigger": "manual",
                "steps": [{"type": "manual"}, {"type": "approval", "name": "Check"}],
                "links": [{"from": 0, "to": 1}]}))
        result = assistant.send("Build a leave workflow and the manager approves it")
        self.assertTrue(result["ready"])
        approval = next(n for n in result["flow"]["nodes"] if n["type"] == "approval")
        self.assertEqual(approval["config"]["approvers"], ["ag_boss"])       # the senior agent

    def test_the_picked_agent_approves_when_the_ai_named_none(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps({
                "ready": True, "name": "Leave", "trigger": "manual",
                "steps": [{"type": "manual"}, {"type": "approval", "name": "Check"}],
                "links": [{"from": 0, "to": 1}]}))
        assistant.facts = {"owner_agent": "ag_sec", "approver": "ag_boss"}
        result = assistant.send("Build it")
        self.assertTrue(result["ready"])
        approval = next(n for n in result["flow"]["nodes"] if n["type"] == "approval")
        self.assertEqual(approval["config"]["approvers"], ["ag_boss"])

    def test_mail_goes_to_the_employee_the_agent_works_for(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps({
                "ready": True, "name": "Note", "trigger": "manual",
                "steps": [{"type": "manual"}, {"type": "email", "name": "Tell Tiya"}],
                "links": [{"from": 0, "to": 1}]}))
        assistant.facts = {"owner_agent": "ag_sec"}
        result = assistant.send("Send a note")
        self.assertTrue(result["ready"])
        mail = next(n for n in result["flow"]["nodes"] if n["type"] == "email_send")
        self.assertEqual(mail["config"]["to"], "tiya@acme.test")

    def test_an_address_in_the_words_is_enough(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps(plan()))
        result = assistant.send("Email hr@acme.test when someone asks for leave")
        self.assertNotIn("mail_to", [q["key"] for q in result["questions"]])

    def test_an_agent_step_uses_the_owning_agent(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps({
                "ready": True, "name": "Mail", "trigger": "manual",
                "steps": [{"type": "manual"}, {"type": "agent", "name": "Read it"}],
                "links": [{"from": 0, "to": 1}]}))
        assistant.facts["owner_agent"] = "ag_sec"
        result = assistant.send("Read the mail")
        self.assertTrue(result["ready"])
        self.assertEqual(result["flow"]["nodes"][1]["config"]["agent_id"], "ag_sec")

    def test_missing_integrations_come_back_for_approval(self):
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: json.dumps({
                "ready": True, "name": "Slack note", "trigger": "manual",
                "steps": [{"type": "manual"},
                          {"type": "http", "name": "Tell Slack",
                           "config": {"url": "https://hooks.slack.test/x"}}],
                "links": [{"from": 0, "to": 1}],
                "integrations": [{"name": "Slack", "type": "REST API",
                                  "url": "https://hooks.slack.test/x"}]}))
        assistant.facts["owner_agent"] = "ag_sec"
        result = assistant.send("Tell Slack when the request is ready")
        self.assertTrue(result["ready"])
        self.assertEqual(result["integrations"][0]["name"], "Slack")
        self.assertEqual(len(result["flow"]["nodes"]), 3)      # agent added as the brain

    def test_a_ready_mail_node_is_understood(self):
        from app.data.integrations import CATALOG, Integration
        CATALOG["project_email"] = Integration(
            "project_email", "Gmail", "Custom", "mail", kind="Project email",
            actions=("Send email", "Read mailbox"), dynamic=True)
        self.addCleanup(CATALOG.pop, "project_email", None)
        # Gmail is now a built-in integration node; the project mailbox still serves
        # the other mail aliases, for example Outlook.
        self.assertEqual(workflow_ai.node_key("Gmail"), "gmail")
        self.assertEqual(workflow_ai.node_key("gmail"), "gmail")
        self.assertEqual(workflow_ai.node_key("Outlook"), "project_email")

    def test_empty_answers_are_refused(self):
        assistant = workflow_ai.WorkflowAssistant("ai_1", ask=lambda *a, **k: "{}")
        assistant.questions = [{"key": "k", "question": "?"}]
        with self.assertRaises(workflow_ai.WorkflowAIError):
            assistant.answer({"k": "  "})

    def test_words_in_number_settings_do_not_break_the_editor(self):
        # A model sometimes writes "completed" where a number belongs. The canvas panel
        # must still open, so the plan keeps a real number there.
        flow = workflow_ai.plan_to_flow({
            "ready": True, "name": "Mail day", "steps": [
                {"type": "manual"},
                {"type": "schedule", "config": {"mode": "Daily", "times": ["08:00"],
                                                "every": "completed",
                                                "retry_failed": "completed"}},
                {"type": "mailbox", "config": {"limit": "completed"}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2}]}, agents=AGENTS)
        keys = [n["type"] for n in flow["nodes"]]
        schedule = flow["nodes"][keys.index("schedule")]
        mailbox = flow["nodes"][keys.index("email_read")]
        self.assertEqual(schedule["config"]["every"], 1)
        self.assertEqual(schedule["config"]["retry_failed"], 0)
        self.assertEqual(mailbox["config"]["limit"], 10)


class NoTemplateReading(unittest.TestCase):
    def test_the_build_does_not_read_the_template_folder(self):
        seen, steps = [], []

        def fake_ask(provider_id, prompt, system=""):
            seen.append(system)
            return json.dumps(plan())

        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=fake_ask, on_event=steps.append)
        result = assistant.send("Build a leave workflow")
        self.assertTrue(result["ready"])
        self.assertNotIn("document templates", seen[0].lower())
        self.assertFalse(any("template" in line.lower() for line in steps))

    def test_a_promise_instead_of_a_plan_is_asked_again_and_built(self):
        answers = iter(["I will build this workflow for you.", json.dumps(plan())])
        steps = []
        assistant = workflow_ai.WorkflowAssistant(
            "ai_1", agents=AGENTS, ask=lambda *a, **k: next(answers),
            on_event=steps.append)
        result = assistant.send("Build a leave workflow")
        self.assertTrue(result["ready"])
        self.assertIn("Asked the AI again for the workflow steps.", steps)


class OldRoutineShapes(unittest.TestCase):
    def test_a_plain_line_as_a_routine_does_not_stop_the_run(self):
        from app.services import executor
        flow = workflow_ai.plan_to_flow(plan(), agents=AGENTS)
        agent = next(n for n in flow["nodes"] if n["type"] == "ai_agent")
        agent["config"]["routines"] = ["Write the minutes"]      # an older saved flow
        result = executor.Executor(flow, dry_run=True).run()
        notes = " ".join(str(s.get("note", "")) for s in result["steps"])
        self.assertIn("1 routine(s)", notes)


class WhenAWorkflowIsWanted(unittest.TestCase):
    def test_a_workflow_request_is_recognised(self):
        self.assertTrue(workflow_ai.looks_like_workflow(
            "hie can you create a secretary work flow"))
        self.assertTrue(workflow_ai.looks_like_workflow(
            "make me a daily routine for the office"))
        self.assertTrue(workflow_ai.looks_like_workflow("I want to automate invoice approval"))
        # The words that name a step (prepare documents, read email) must not stop the build.
        self.assertTrue(workflow_ai.looks_like_workflow(
            "create secretary workflow for daily work like read email prepare documents "
            "send email to the secretary for approval another send the email to director"))

    def test_a_document_or_a_plain_question_is_not_a_workflow(self):
        self.assertFalse(workflow_ai.looks_like_workflow("what is the weather today"))
        self.assertFalse(workflow_ai.looks_like_workflow("write a report about our workflow"))
        self.assertFalse(workflow_ai.looks_like_workflow(
            "Create a polished report, spreadsheet or PDF with Python"))


if __name__ == "__main__":
    unittest.main()
