"""Scheduled runs: the clock, the role document folder and the email attachment."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.agents.channels import ChannelConfig
from app.data import sample
from app.services import node_config as nc
from app.services import run_schedule
from app.services.auto_runner import AutoRunner, parse_approval_reply
from app.services.executor import Executor


class FakeWorkspace:
    """The project folder, with the three methods the stores use."""

    def __init__(self, root):
        self.path = Path(root)

    def folder(self, name):
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self, relative):
        return self.path / relative

    def write_json(self, relative, data):
        target = self._file(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def read_json(self, relative, default=None):
        target = self._file(relative)
        if not target.exists():
            return default
        return json.loads(target.read_text(encoding="utf-8"))

    def flow_stems(self):
        return sorted(p.stem for p in self.folder("workflows").glob("*.flow"))

    def load_flow(self, stem):
        return self.read_json(f"workflows/{stem}.flow")


def patch_people():
    """An employee with an agent, in the sample lists the nodes read."""
    old = (list(sample.EMPLOYEES), list(sample.AGENTS))
    sample.EMPLOYEES[:] = [
        {"id": "emp_sec", "name": "Tiya", "position": "Secretary", "department": "Office",
         "email": "tiya@acme.test", "phone": "265888111222", "manager_id": ""},
        {"id": "emp_dir", "name": "Mary", "position": "Director", "department": "Office",
         "email": "mary@acme.test", "phone": "265888333444", "manager_id": ""},
    ]
    sample.AGENTS[:] = [
        {"id": "ag_sec", "name": "Secretary Agent", "employee_id": "emp_sec"},
        {"id": "ag_dir", "name": "Director Agent", "employee_id": "emp_dir"},
    ]
    return lambda: (sample.EMPLOYEES.__setitem__(slice(None), old[0]),
                    sample.AGENTS.__setitem__(slice(None), old[1]))


class Clock(unittest.TestCase):
    def test_daily_weekly_monthly_and_every(self):
        daily = {"mode": "Daily", "times": ["08:00", "13:30"]}
        self.assertTrue(run_schedule.is_due(daily, datetime(2026, 12, 11, 8, 0)))
        self.assertTrue(run_schedule.is_due(daily, datetime(2026, 12, 11, 13, 30)))
        self.assertFalse(run_schedule.is_due(daily, datetime(2026, 12, 11, 8, 1)))
        weekly = {"mode": "Weekly", "times": ["08:00"], "days": ["Fri"]}
        self.assertTrue(run_schedule.is_due(weekly, datetime(2026, 12, 11, 8, 0)))
        self.assertFalse(run_schedule.is_due(weekly, datetime(2026, 12, 12, 8, 0)))
        monthly = {"mode": "Monthly", "times": ["09:00"], "day_of_month": 11}
        self.assertTrue(run_schedule.is_due(monthly, datetime(2026, 12, 11, 9, 0)))
        every = {"mode": "Every N minutes", "every": 15}
        self.assertTrue(run_schedule.is_due(every, datetime(2026, 12, 11, 8, 15)))
        self.assertFalse(run_schedule.is_due(every, datetime(2026, 12, 11, 8, 16)))
        hours = {"mode": "Every N hours", "every": 2}
        self.assertTrue(run_schedule.is_due(hours, datetime(2026, 12, 11, 10, 0)))
        self.assertFalse(run_schedule.is_due(hours, datetime(2026, 12, 11, 11, 0)))

    def test_cron_and_dates(self):
        cron = {"mode": "Cron expression", "cron": "0 8 * * 1-5"}
        self.assertTrue(run_schedule.is_due(cron, datetime(2026, 12, 11, 8, 0)))     # Friday
        self.assertFalse(run_schedule.is_due(cron, datetime(2026, 12, 12, 8, 0)))  # Saturday
        daily = {"mode": "Daily", "times": ["08:00"], "start": "2027-01-01"}
        self.assertFalse(run_schedule.is_due(daily, datetime(2026, 12, 11, 8, 0)))

    def test_a_typed_time_is_read(self):
        self.assertEqual(run_schedule.parse_time("08:30"), (8, 30))
        self.assertIsNone(run_schedule.parse_time("8.30"))


class RoleFolder(unittest.TestCase):
    def test_the_folder_follows_the_job(self):
        restore = patch_people()
        self.addCleanup(restore)
        self.assertEqual(nc.role_folder("ag_sec"), "secretary")
        self.assertEqual(nc.role_folder("ag_dir"), "director")


class ScheduledRun(unittest.TestCase):
    """A schedule starts a live run: a real file, in the job folder, sent by email."""

    def setUp(self):
        self.cleanup_people = patch_people()
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FakeWorkspace(self.tmp.name)

    def tearDown(self):
        self.cleanup_people()
        self.tmp.cleanup()

    def flow(self):
        return {
            "id": "wf_sec", "name": "Secretary day", "links": {"agent_id": "ag_sec"},
            "nodes": [
                {"id": "t", "type": "schedule", "trigger": True,
                 "config": {**nc.default_config("schedule"), "mode": "Daily",
                            "times": ["08:00"]}},
                {"id": "d", "type": "doc_word", "name": "Day report",
                 "config": {**nc.default_config("doc_word"), "action": "Create document",
                            "path": "day-report.docx", "title": "Day report",
                            "paragraphs": "The agenda for today."}},
                {"id": "e", "type": "email_send", "name": "Send to the Director",
                 "config": {**nc.default_config("email_send"), "to": "mary@acme.test",
                            "subject": "Day report", "body": "The report is attached.",
                            "attachments": []}},
            ],
            "edges": [{"from": "t", "port": 0, "to": "d"},
                      {"from": "d", "port": 0, "to": "e"}],
        }

    def test_a_due_workflow_runs_once_and_attaches_the_document(self):
        self.workspace.write_json("workflows/secretary-day.flow", self.flow())
        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        runner = AutoRunner(self.workspace, mail=mail,
                            mail_send=lambda cfg, to, subject, body, files:
                            sent.append((to, subject, files)))

        morning = datetime(2026, 12, 11, 8, 0)
        first = runner.tick(morning)
        self.assertEqual([r["status"] for r in first["ran"]], ["success"], first)
        self.assertTrue(sent)
        saved = Path(self.tmp.name) / "documents" / "secretary" / "day-report.docx"
        self.assertTrue(saved.exists())
        # Every run also makes the folders a document can go in.
        self.assertTrue((Path(self.tmp.name) / "documents" / "secretary" / "reports").is_dir())
        self.assertTrue((Path(self.tmp.name) / "documents" / "reports").is_dir())
        self.assertEqual(sent[0][2], [str(saved)])
        self.assertEqual(sent[0][0], "mary@acme.test")

        again = runner.tick(morning)
        self.assertEqual(again["ran"], [])          # the same minute never runs twice
        self.assertEqual(len(sent), 1)
        self.assertEqual(AutoRunner(self.workspace).tick(datetime(2026, 12, 11, 8, 1))["ran"], [])

    def test_the_run_is_saved_in_the_history(self):
        self.workspace.write_json("workflows/secretary-day.flow", self.flow())
        AutoRunner(self.workspace, mail=ChannelConfig()).tick(datetime(2026, 12, 11, 8, 0))
        records = list((Path(self.tmp.name) / "runs").glob("*.json"))
        self.assertEqual(len(records), 1)
        saved = json.loads(records[0].read_text())
        self.assertEqual(saved["mode"], "schedule")


class ApprovalByMessage(unittest.TestCase):
    def setUp(self):
        self.cleanup_people = patch_people()
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FakeWorkspace(self.tmp.name)

    def tearDown(self):
        self.cleanup_people()
        self.tmp.cleanup()

    def test_the_request_is_emailed_with_the_file(self):
        from app.services.approvals import ApprovalStore
        flow = {"id": "wf", "name": "Contract", "links": {"agent_id": "ag_sec"},
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {}},
                          {"id": "a", "type": "approval", "name": "Director approves",
                           "config": {**nc.default_config("approval"),
                                      "approvers": ["ag_dir"], "notify_via": "Email"}}],
                "edges": [{"from": "t", "port": 0, "to": "a"}]}
        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        result = Executor(flow, dry_run=False, approvals=ApprovalStore(self.workspace),
                          mail=mail, workspace=self.workspace,
                          mail_send=lambda cfg, to, subject, body, files:
                          sent.append((to, subject, body, files))).run()
        step = result["steps"][-1]
        self.assertEqual(result["status"], "waiting")
        self.assertEqual(sent[0][0], "mary@acme.test")
        # The buttons open a page that writes the answer to the database. No reply needed.
        self.assertIn("http://127.0.0.1:8765/approve?id=", sent[0][2])
        self.assertIn("You do not need to reply", sent[0][2])
        self.assertIn("Emailed 1 approver", step["note"])

    def test_in_app_also_emails_when_the_mailbox_is_ready(self):
        from app.services.approvals import ApprovalStore
        flow = {"id": "wf", "name": "Contract", "links": {"agent_id": "ag_sec"},
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {}},
                          {"id": "a", "type": "approval", "name": "Director approves",
                           "config": {**nc.default_config("approval"),
                                      "approvers": ["ag_dir"], "notify_via": "In app"}}],
                "edges": [{"from": "t", "port": 0, "to": "a"}]}
        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        result = Executor(flow, dry_run=False, approvals=ApprovalStore(self.workspace),
                          mail=mail, workspace=self.workspace,
                          mail_send=lambda cfg, to, subject, body, files:
                          sent.append((to, subject, body, files))).run()
        step = result["steps"][-1]
        self.assertEqual(sent[0][0], "mary@acme.test")
        self.assertIn("Also emailed 1 approver", step["note"])

    def test_an_approval_email_that_fails_is_reported_on_the_step(self):
        from app.services.approvals import ApprovalStore

        def fail(cfg, to, subject, body, files):
            raise RuntimeError("SMTP: login refused")

        flow = {"id": "wf", "name": "Contract", "links": {"agent_id": "ag_sec"},
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {}},
                          {"id": "a", "type": "approval", "name": "Director approves",
                           "config": {**nc.default_config("approval"),
                                      "approvers": ["ag_dir"], "notify_via": "Email"}}],
                "edges": [{"from": "t", "port": 0, "to": "a"}]}
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        result = Executor(flow, dry_run=False, approvals=ApprovalStore(self.workspace),
                          mail=mail, workspace=self.workspace, mail_send=fail).run()
        step = result["steps"][-1]
        self.assertEqual(result["status"], "waiting")
        self.assertIn("did not go out", step["note"])
        self.assertIn("login refused", step["note"])

    def test_a_reply_approves_the_request(self):
        from app.agents.store import OrgStore
        from app.services.approvals import ApprovalStore, APPROVED

        store = OrgStore(self.workspace.folder("agents") / "agents.db")
        person_id = store.save_employee(name="Mary", position="Director", email="mary@acme.test")
        person = store.get_employee(person_id)
        store.close()
        sample.EMPLOYEES[:] = [person]
        sample.AGENTS[:] = [{"id": "ag_dir", "name": "Director Agent",
                             "employee_id": person["id"]}]

        approvals = ApprovalStore(self.workspace)
        record = approvals.create(flow_id="wf", flow_name="Contract", run_id="r", node_id="a",
                                  config={"approvers": ["ag_dir"], "timeout_hours": 24,
                                          "on_timeout": "Reject"})
        mail = ChannelConfig(imap_host="imap.test", imap_user="bot@acme.test",
                             secrets={"imap_password": "x"})
        runner = AutoRunner(self.workspace, mail=mail, approvals=approvals,
                            mail_fetch=lambda cfg, **kw: [{
                                "from": "mary@acme.test", "subject": "Re: approval",
                                "text": f"APPROVE {record['id']}"}])
        result = {"notes": []}
        runner.check_approval_replies(result)
        self.assertEqual(approvals.store.get(record["id"])["status"], APPROVED)
        self.assertTrue(any("approved" in n for n in result["notes"]))

    def test_the_reply_parser(self):
        self.assertEqual(parse_approval_reply("Re: x", "APPROVE ap_123abc"),
                         ("ap_123abc", True))
        self.assertEqual(parse_approval_reply("", "reject AP_123abc not this one"),
                         ("ap_123abc", False))
        self.assertIsNone(parse_approval_reply("Hello", "See you tomorrow"))


class ApprovalFollowUp(unittest.TestCase):
    """A decision by email sends the work on to the next step, for example the director."""

    def setUp(self):
        from app.agents.store import OrgStore

        self.cleanup_people = patch_people()
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FakeWorkspace(self.tmp.name)
        # An answer by email is accepted only from a person in the staff list.
        store = OrgStore(self.workspace.folder("agents") / "agents.db")
        secretary = store.save_employee(name="Tiya", position="Secretary",
                                        email="tiya@acme.test", emp_id="emp_sec")
        director = store.save_employee(name="Mary", position="Director",
                                       email="mary@acme.test", emp_id="emp_dir")
        self.sec_agent = store.create_agent(secretary, "Secretary", [])
        self.dir_agent = store.create_agent(director, "Director", [])
        store.close()
        sample.AGENTS[:] = [
            {"id": self.sec_agent, "name": "Secretary Agent", "employee_id": secretary},
            {"id": self.dir_agent, "name": "Director Agent", "employee_id": director},
        ]

    def tearDown(self):
        self.cleanup_people()
        self.tmp.cleanup()

    def flow(self):
        return {
            "id": "wf_flow", "name": "Secretary flow", "links": {"agent_id": self.sec_agent},
            "nodes": [
                {"id": "t", "type": "schedule", "trigger": True,
                 "config": {**nc.default_config("schedule"), "mode": "Daily",
                            "times": ["08:00"]}},
                {"id": "a", "type": "approval", "name": "Secretary approves",
                 "config": {**nc.default_config("approval"), "approvers": [self.sec_agent],
                            "notify_via": "Email"}},
                {"id": "e", "type": "email_send", "name": "Send to Director",
                 "config": {**nc.default_config("email_send"), "to": "mary@acme.test",
                            "subject": "Daily report", "body": "Approved.",
                            "attachments": []}},
            ],
            "edges": [{"from": "t", "port": 0, "to": "a"},
                      {"from": "a", "port": 0, "to": "e"}],
        }

    def test_the_clock_handles_an_aware_due_time(self):
        from datetime import timezone
        from app.services.approvals import ApprovalStore

        approvals = ApprovalStore(self.workspace)
        approvals.create(flow_id="wf", flow_name="X", run_id="r", node_id="a",
                         config={"approvers": ["ag_sec"], "timeout_hours": 24,
                                 "on_timeout": "Reject"},
                         now=datetime.now(timezone.utc))
        outcome = AutoRunner(self.workspace, approvals=approvals,
                             mail=ChannelConfig()).tick(datetime.now())
        self.assertEqual([e for e in outcome["errors"] if e.startswith("Approvals:")], [])

    def test_the_approval_email_has_buttons_that_answer_by_email(self):
        from app.services.executor import _approval_html

        html = _approval_html("Please approve the report.", "ap_123abc", "bot@acme.test")
        self.assertIn("mailto:bot@acme.test?subject=APPROVE%20ap_123abc", html)
        self.assertIn("mailto:bot@acme.test?subject=REJECT%20ap_123abc", html)
        self.assertIn("Approve", html)

    def test_a_reply_continues_the_workflow_to_the_director(self):
        self.workspace.write_json("workflows/secretary.flow", self.flow())
        sent = []
        mail = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                             mail_from="bot@acme.test", secrets={"smtp_password": "x"})
        runner = AutoRunner(self.workspace, mail=mail,
                            mail_send=lambda cfg, to, subject, body, files:
                            sent.append((to, subject)))
        waiting = runner.tick(datetime(2026, 12, 11, 8, 0))
        self.assertEqual([r["status"] for r in waiting["ran"]], ["waiting"], waiting)
        self.assertEqual(sent[0][0], "tiya@acme.test")
        record = runner.approvals.pending()[0]

        replies = [{"from": "tiya@acme.test", "subject": f"APPROVE {record['id']}",
                    "text": ""}]
        inbox = AutoRunner(
            self.workspace,
            mail=ChannelConfig(imap_host="imap.test", imap_user="bot@acme.test",
                               secrets={"imap_password": "x"}),
            approvals=runner.approvals, runs=runner.runs,
            mail_send=lambda cfg, to, subject, body, files: sent.append((to, subject)),
            mail_fetch=lambda cfg, **kw: replies)
        result = {"notes": []}
        inbox.check_approval_replies(result)
        inbox.resume_decided(result)
        self.assertEqual(sent[-1], ("mary@acme.test", "Daily report"))
        self.assertTrue(any("Secretary flow" in note and "success" in note
                            for note in result["notes"]), result)


class RealStaffContact(unittest.TestCase):
    def test_the_staff_list_address_is_used_for_the_approver(self):
        from app.agents.store import OrgStore

        old = (list(sample.EMPLOYEES), list(sample.AGENTS))
        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            store = OrgStore(workspace.folder("agents") / "agents.db")
            person_id = store.save_employee(name="Tiya", position="Secretary",
                                            email="real@acme.test")
            agent_id = store.create_agent(person_id, "Secretary", [])
            person = store.get_employee(person_id)
            store.close()
            try:
                sample.EMPLOYEES[:] = [{**person, "email": "old@acme.test"}]
                sample.AGENTS[:] = [{"id": agent_id, "name": "Secretary Agent",
                                     "employee_id": person["id"]}]
                executor = Executor({"id": "wf", "nodes": [], "edges": [],
                                     "links": {"agent_id": agent_id}},
                                    workspace=workspace)
                contacts = executor._approver_contacts({"approvers": [agent_id]})
                self.assertEqual(contacts[0][1], "real@acme.test")
            finally:
                sample.EMPLOYEES[:] = old[0]
                sample.AGENTS[:] = old[1]


class ChannelTests(unittest.TestCase):
    """The test buttons in Settings → Channels: they say what worked and what did not."""

    def test_the_mail_test_sends_and_reads(self):
        from app.agents import channels

        class Box:
            def __init__(self):
                self.logged_in = False

            def login(self, user, password):
                self.logged_in = (user, password)

            def select(self, folder):
                return "OK", []

            def logout(self):
                return "BYE", []

        box = Box()
        sent = []
        cfg = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test",
                            mail_from="bot@acme.test", imap_host="imap.test",
                            imap_user="bot@acme.test", secrets={"smtp_password": "x",
                                                                  "imap_password": "y"})
        result = channels.test_mail(cfg, "me@gmail.test",
                                    send=lambda c, a, s, b: sent.append(a),
                                    connect=lambda host, port: box)
        self.assertTrue(result["ok"], result)
        self.assertEqual(sent, ["me@gmail.test"])
        self.assertEqual(box.logged_in, ("bot@acme.test", "y"))
        self.assertEqual(len(result["lines"]), 2)

    def test_the_mail_test_names_a_failed_send(self):
        from app.agents import channels

        def fail(c, a, s, b):
            raise channels.DeliveryError("SMTP: bad password")

        cfg = ChannelConfig(smtp_host="smtp.test", smtp_user="bot@acme.test")
        result = channels.test_mail(cfg, "me@gmail.test", send=fail)
        self.assertFalse(result["ok"])
        self.assertIn("bad password", " ".join(result["lines"]))

    def test_the_message_test_sends_and_reports_a_missing_channel(self):
        from app.agents import channels

        sent = []
        cfg = ChannelConfig(whatsapp_phone_id="123", secrets={"whatsapp_token": "t"})
        result = channels.test_message(cfg, "265991234567",
                                       send=lambda a, b: sent.append(a))
        self.assertTrue(result["ok"], result)
        self.assertEqual(sent, ["265991234567"])
        missing = channels.test_message(ChannelConfig(), "265991234567")
        self.assertFalse(missing["ok"])
        self.assertIn("not ready", " ".join(missing["lines"]))


class RoleFolders(unittest.TestCase):
    def test_a_run_makes_the_role_and_reports_folders(self):
        from app.services import office_files as of

        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            of.ensure_run_folders(workspace, "secretary")
            root = Path(tmp) / "documents"
            self.assertTrue((root / "secretary").is_dir())
            self.assertTrue((root / "secretary" / "reports").is_dir())
            self.assertTrue((root / "reports").is_dir())


class AttachmentNames(unittest.TestCase):
    def test_a_plain_name_is_read_from_the_role_folder(self):
        restore = patch_people()
        self.addCleanup(restore)
        with tempfile.TemporaryDirectory() as tmp:
            workspace = FakeWorkspace(tmp)
            folder = Path(tmp) / "documents" / "secretary"
            folder.mkdir(parents=True)
            (folder / "letter.docx").write_bytes(b"x")
            flow = {"id": "wf", "name": "Mail", "links": {"agent_id": "ag_sec"},
                    "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {}},
                              {"id": "e", "type": "email_send", "name": "Send",
                               "config": {**nc.default_config("email_send"),
                                          "to": "mary@acme.test", "body": "Attached",
                                          "attachments": ["letter.docx"]}}],
                    "edges": [{"from": "t", "port": 0, "to": "e"}]}
            sent = []
            Executor(flow, dry_run=False, mail=ChannelConfig(), workspace=workspace,
                     mail_send=lambda c, a, s, b, f: sent.append(f)).run()
        self.assertEqual(sent[0], [str(folder / "letter.docx")])


if __name__ == "__main__":
    unittest.main()
