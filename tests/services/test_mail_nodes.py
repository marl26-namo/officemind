"""Send email and Read mailbox: the tools a workflow (and the AI) uses for mail."""
import tempfile
import unittest

from app.agents.channels import ChannelConfig, fetch_mail
from app.data.integrations import CATALOG
from app.services import node_config as nc
from app.services import workflow_ai
from app.services.executor import Executor


def flow_with(*nodes):
    ids = [n["id"] for n in nodes]
    edges = [{"from": ids[i], "port": 0, "to": ids[i + 1]} for i in range(len(ids) - 1)]
    return {"id": "wf_mail", "name": "Mail", "nodes": list(nodes), "edges": edges}


def mail_nodes(send_cfg=None, read_cfg=None, sample=None):
    nodes = [{"id": "t", "type": "manual", "trigger": True,
              "config": {"sample": sample or []}}]
    if send_cfg is not None:
        nodes.append({"id": "s", "type": "email_send", "name": "Reply", "config": send_cfg})
    if read_cfg is not None:
        nodes.append({"id": "r", "type": "email_read", "name": "Read mail", "config": read_cfg})
    return flow_with(*nodes)


class NodesExist(unittest.TestCase):
    def test_both_nodes_are_in_the_catalog_and_have_settings(self):
        for key in ("email_send", "email_read"):
            self.assertIn(key, CATALOG)
        self.assertEqual(nc.profile_for("email_send"), "email")
        self.assertEqual(nc.profile_for("email_read"), "mailbox")
        send = nc.default_config("email_send")
        self.assertEqual(send["attachments"], [])
        read = nc.default_config("email_read")
        self.assertEqual((read["folder"], read["limit"]), ("INBOX", 10))

    def test_the_panel_says_what_is_missing(self):
        # An empty "to" is the automatic choice, so only the body is required.
        self.assertEqual(nc.problems("email_send", nc.default_config("email_send")),
                         ["Enter the message body."])
        ready = {**nc.default_config("email_send"), "to": "a@b.test", "body": "Hi"}
        self.assertEqual(nc.problems("email_send", ready), [])
        self.assertEqual(nc.summary("email_send", ready), "To a@b.test")

    def test_the_ai_can_name_them_in_plain_words(self):
        self.assertEqual(workflow_ai.node_key("email"), "email_send")
        self.assertEqual(workflow_ai.node_key("Send email"), "email_send")
        self.assertEqual(workflow_ai.node_key("mailbox"), "email_read")
        self.assertEqual(workflow_ai.node_key("Read mail"), "email_read")


class SendStep(unittest.TestCase):
    def test_dry_run_sends_nothing_and_says_so(self):
        cfg = {**nc.default_config("email_send"), "to": "{{email}}", "body": "Hello {{name}}"}
        result = Executor(mail_nodes(cfg, sample=[{"key": "email", "value": "a@b.test"},
                                                 {"key": "name", "value": "Tiya"}])).run()
        step = result["steps"][-1]
        self.assertEqual(step["status"], "success")
        self.assertIn("Dry run", step["note"])
        self.assertEqual(step["requests"][0]["to"], "a@b.test")

    def test_a_live_run_uses_the_project_mailbox(self):
        cfg = {**nc.default_config("email_send"), "to": "{{email}}", "subject": "Your leave",
               "body": "Hello {{name}}, approved.", "save_as": "sent"}
        sent = []

        def sender(mail_cfg, to, subject, body, files):
            sent.append((mail_cfg, to, subject, body, files))
        result = Executor(mail_nodes(cfg, sample=[{"key": "email", "value": "a@b.test"},
                                                 {"key": "name", "value": "Tiya"}]),
                          dry_run=False, mail=ChannelConfig(), mail_send=sender).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(sent[0][1:4], ("a@b.test", "Your leave", "Hello Tiya, approved."))
        self.assertIn("Sent to a@b.test", result["steps"][-1]["note"])

    def test_no_mailbox_gives_a_clear_error(self):
        cfg = {**nc.default_config("email_send"), "to": "a@b.test", "body": "Hi"}
        result = Executor(mail_nodes(cfg), dry_run=False).run()
        self.assertEqual(result["status"], "error")
        self.assertIn("Channels", result["steps"][-1]["note"])

    def test_no_recipient_and_no_agent_owner_stops_the_step(self):
        cfg = {**nc.default_config("email_send"), "body": "Hi"}
        result = Executor(mail_nodes(cfg)).run()
        self.assertEqual(result["status"], "error")
        self.assertIn("recipient", result["steps"][-1]["note"])

    def test_automatic_recipient_uses_the_agents_employee(self):
        cfg = {**nc.default_config("email_send"), "body": "Hi"}
        flow = mail_nodes(cfg)
        flow["links"] = {"agent_id": "ag_sec"}
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path
            from app.agents.store import OrgStore

            class FakeWorkspace:
                path = Path(tmp)

                @staticmethod
                def folder(name):
                    folder = Path(tmp) / name
                    folder.mkdir(parents=True, exist_ok=True)
                    return folder

            ws = FakeWorkspace()
            store = OrgStore(ws.folder("agents") / "agents.db")
            emp = store.save_employee(name="Tiya", position="Secretary", email="tiya@acme.test")
            agent_id = store.create_agent(emp, "Secretary", [{"id": "x", "name": "X",
                                        "intent": "custom", "keywords": ["x"],
                                        "steps": [{"type": "notify", "to": "requester", "text": "x"}]}])
            store.close()
            flow["links"] = {"agent_id": agent_id}
            sent = []
            result = Executor(flow, dry_run=False, mail=ChannelConfig(), workspace=ws,
                              mail_send=lambda c, to, s, b, f: sent.append(to)).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(sent, ["tiya@acme.test"])


class ReadStep(unittest.TestCase):
    def test_messages_are_saved_for_later_steps(self):
        cfg = nc.default_config("email_read")
        seen = {}

        def reader(mail_cfg, **kw):
            seen.update(kw)
            return [{"from": "a@b.test", "subject": "Leave", "text": "I need leave on 14 Dec"}]
        result = Executor(mail_nodes(None, cfg), dry_run=False, mail=ChannelConfig(),
                          mail_fetch=reader).run()
        self.assertEqual(seen["folder"], "INBOX")
        self.assertTrue(seen["unread_only"])
        self.assertIn("1 message", result["steps"][-1]["note"])

    def test_fetch_reads_its_own_mailbox(self):
        box = {}

        class FakeBox:
            def login(self, user, password): box["login"] = (user, password)
            def select(self, folder): box["folder"] = folder
            def search(self, *a): return "OK", [b"1 2"]
            def fetch(self, number, what):
                raw = (b"From: A <a@b.test>\r\nSubject: Hi\r\n"
                       b"Message-ID: <1@x>\r\nContent-Type: text/plain\r\n\r\nHello there")
                return "OK", [(b"1", raw)]
            def store(self, *a): box.setdefault("seen", []).append(a[0])
            def logout(self): box["closed"] = True
        cfg = ChannelConfig(imap_host="h", imap_user="u", imap_folder="INBOX", imap_security="ssl",
                            secrets={"imap_password": "p"})
        messages = fetch_mail(cfg, limit=2, connect=lambda *a: FakeBox())
        self.assertEqual(box["login"], ("u", "p"))
        self.assertEqual(box["folder"], "INBOX")
        self.assertEqual(messages[0]["subject"], "Hi")
        self.assertEqual(messages[0]["text"], "Hello there")
        self.assertEqual(len(box["seen"]), 2)


class AiPlan(unittest.TestCase):
    def test_an_email_step_becomes_a_real_node(self):
        flow = workflow_ai.plan_to_flow({"ready": True, "name": "Reply to mail", "steps": [
            {"type": "manual"},
            {"type": "email_read", "name": "Check the inbox"},
            {"type": "email_send", "name": "Answer the person",
             "config": {"to": "{{mail.0.from}}", "subject": "Re: leave", "body": "We got it."}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2}]},
            agent_id="ag_sec", agents=[{"id": "ag_sec", "name": "Secretary Agent"}])
        kinds = [n["type"] for n in flow["nodes"]]
        # The agent runs the workflow, so the app puts its step right after the start.
        self.assertEqual(kinds, ["manual", "ai_agent", "email_read", "email_send"])
        self.assertEqual(flow["nodes"][3]["config"]["to"], "{{mail.0.from}}")
        self.assertEqual(flow["links"]["agent_id"], "ag_sec")      # mail flows belong to an agent

    def test_a_second_mail_node_is_not_made(self):
        flow = workflow_ai.plan_to_flow({"ready": True, "name": "Mail twice", "steps": [
            {"type": "manual"},
            {"type": "email_read", "name": "Check the inbox"},
            {"type": "email_read", "name": "Check it again"},
            {"type": "email_send", "name": "Answer", "config": {"body": "We got it."}},
            {"type": "email_send", "name": "Answer again", "config": {"body": "Bye."}}],
            "links": [{"from": 0, "to": 1}, {"from": 1, "to": 2},
                      {"from": 2, "to": 3}, {"from": 3, "to": 4}]},
            agent_id="ag_sec", agents=[{"id": "ag_sec", "name": "Secretary Agent"}])
        kinds = [n["type"] for n in flow["nodes"]]
        self.assertEqual(kinds.count("email_read"), 1)
        self.assertEqual(kinds.count("email_send"), 1)
        # The links jump over the steps that were not made, so the chain stays whole.
        edges = {(e["from"], e["to"]) for e in flow["edges"]}
        self.assertEqual(edges, {("n_01", "n_agent"), ("n_agent", "n_02"),
                                 ("n_02", "n_04")})


if __name__ == "__main__":
    unittest.main()
