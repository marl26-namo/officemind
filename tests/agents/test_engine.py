import tempfile
import unittest
from datetime import datetime

from app.agents.engine import Engine, Inbound
from app.agents.store import OrgStore, ValidationError
from app.agents.workflows import WorkflowError, template_for, validate_workflows

NOW = datetime(2026, 12, 7, 9, 0)  # a Monday


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = NOW
        self.store = OrgStore(f"{self.tmp.name}/org.db", clock=lambda: self.now)
        self.addCleanup(self.store.close)
        s = self.store
        self.ceo = s.save_employee(name="Chikondi Mwale", position="Director", email="ceo@acme.test",
                                   phone="+265 999 000 001", channel="both")
        self.mgr = s.save_employee(name="Grace Phiri", position="Operations Manager", department="Operations",
                                   email="grace@acme.test", manager_id=self.ceo)
        self.sec = s.save_employee(name="Tiyamike Banda", position="Secretary", department="Operations",
                                   email="tiya@acme.test", phone="265888111222", manager_id=self.mgr,
                                   channel="both", annual_leave_days=5)
        self.fin = s.save_employee(name="Kondwani Zulu", position="Finance Officer", department="Finance",
                                   email="kondwani@acme.test", manager_id=self.ceo)
        self.john1 = s.save_employee(name="John Banda", position="Driver", department="Operations",
                                     email="jb@acme.test", manager_id=self.mgr)
        self.john2 = s.save_employee(name="John Phiri", position="Clerk", department="Finance",
                                     email="jp@acme.test", manager_id=self.mgr)
        for emp, role in ((self.sec, "Secretary"), (self.mgr, "Manager"), (self.fin, "Finance")):
            s.create_agent(emp, role, template_for(role))
        self.engine = Engine(s)

    def say(self, who: str, text: str, channel="email", **kw):
        emp = self.store.get_employee(who)
        addr = emp["email"] if channel == "email" else emp["phone"]
        self.engine.handle_inbound(Inbound(channel, addr, text, **kw))

    def outbox_to(self, who: str, channel=None):
        rows = [r for r in self.store.list_outbox(500) if r["employee_id"] == who
                or (r["employee_id"] is None and r["address"] in (
                    self.store.get_employee(who)["email"], self.store.get_employee(who)["phone"]))]
        return [r for r in rows if channel in (None, r["channel"])]


class LeaveTests(Base):
    def test_full_approval_flow_deducts_balance(self):
        self.say(self.sec, "I need leave from 14 Dec to 15 Dec")  # Mon-Tue = 2 days
        req = self.store.list_requests()[0]
        self.assertEqual((req["status"], req["approver_id"]), ("pending", self.mgr))
        ask = [r for r in self.outbox_to(self.mgr) if "Approval needed" in r["body"]]
        self.assertTrue(ask and "LV-1" in ask[0]["body"])
        self.say(self.mgr, "APPROVE LV-1")
        req = self.store.get_request(1)
        self.assertEqual(req["status"], "approved")
        self.assertEqual(self.store.balance(self.sec, "annual"), 3)
        self.assertTrue(any("approved" in r["body"] for r in self.outbox_to(self.sec)))

    def test_bare_yes_from_only_pending_approver(self):
        self.say(self.sec, "annual leave tomorrow")
        self.say(self.mgr, "yes")
        self.assertEqual(self.store.get_request(1)["status"], "approved")

    def test_reject_notifies_with_reason_and_keeps_balance(self):
        self.say(self.sec, "leave on 14 Dec")
        self.say(self.mgr, "reject LV-1 busy week")
        self.assertEqual(self.store.get_request(1)["status"], "rejected")
        self.assertEqual(self.store.balance(self.sec, "annual"), 5)
        self.assertTrue(any("busy week" in r["body"] for r in self.outbox_to(self.sec)))

    def test_insufficient_balance_rejected_before_approval(self):
        self.say(self.sec, "I need leave from 14 Dec to 22 Dec")  # 7 working days > 5
        self.assertEqual(self.store.get_request(1)["status"], "rejected")
        self.assertFalse([r for r in self.outbox_to(self.mgr) if "Approval needed" in r["body"]])

    def test_missing_dates_are_asked_then_resumed(self):
        self.say(self.sec, "I want to take leave")
        self.assertEqual(self.store.get_request(1)["status"], "collecting")
        self.say(self.sec, "21 Dec for 2 days")
        self.assertEqual(self.store.get_request(1)["status"], "pending")

    def test_only_the_current_approver_can_decide(self):
        self.say(self.sec, "leave tomorrow")
        self.say(self.fin, "approve LV-1")
        self.assertEqual(self.store.get_request(1)["status"], "pending")
        self.assertEqual(self.engine.decide(1, True, approver_id=self.fin),
                         "That request isn't waiting for your decision.")

    def test_manager_on_leave_escalates_to_their_manager(self):
        self.store.record_leave(0, self.mgr, "annual", "2026-12-07", "2026-12-18", 10)
        self.say(self.sec, "leave on 21 Dec")
        self.assertEqual(self.store.get_request(1)["approver_id"], self.ceo)

    def test_overlap_with_existing_leave_rejected(self):
        self.store.record_leave(0, self.sec, "annual", "2026-12-14", "2026-12-14", 1)
        self.say(self.sec, "leave on 14 Dec")
        self.assertEqual(self.store.get_request(1)["status"], "rejected")

    def test_top_of_chain_with_no_manager_skips_approval(self):
        self.store.create_agent(self.ceo, "Manager", template_for("Manager"))
        self.say(self.ceo, "leave on 21 Dec")
        self.assertEqual(self.store.get_request(1)["status"], "approved")


class ForwardTests(Base):
    def test_forward_to_unique_name_with_surname_in_message(self):
        self.say(self.sec, "tell Kondwani Zulu the budget meeting moved to 3pm")
        mail = [r for r in self.outbox_to(self.fin) if "budget meeting" in r["body"]]
        self.assertEqual(len(mail), 1)
        self.assertIn("Tiyamike Banda", mail[0]["body"])
        self.assertNotIn("Zulu the", mail[0]["body"])

    def test_ambiguous_name_asks_then_picks_by_number(self):
        self.say(self.sec, "tell John the van is ready")
        self.assertEqual(self.store.get_request(1)["status"], "collecting")
        self.say(self.sec, "2")
        self.assertEqual(self.store.get_request(1)["status"], "approved")
        self.assertTrue(any("van is ready" in r["body"] for r in self.outbox_to(self.john2)))

    def test_surname_in_message_disambiguates(self):
        self.say(self.sec, "tell John Phiri the van is ready")
        self.assertTrue(any("van is ready" in r["body"] for r in self.outbox_to(self.john2)))
        self.assertFalse(any("van is ready" in r["body"] for r in self.outbox_to(self.john1)))

    def test_forward_by_position_manager_and_ambiguous_department(self):
        self.say(self.sec, "let the Finance Officer know that the report is ready")
        self.assertTrue(any("report is ready" in r["body"] for r in self.outbox_to(self.fin)))
        self.say(self.sec, "tell finance the audit starts Monday")  # two people in Finance
        self.assertEqual(self.store.get_request(2)["status"], "collecting")
        self.say(self.sec, "cancel")
        self.say(self.sec, "tell my manager the printer is broken")
        self.assertTrue(any("printer is broken" in r["body"] for r in self.outbox_to(self.mgr)))

    def test_forward_uses_both_channels_and_attaches_files_on_email(self):
        self.say(self.fin, "forward this to Tiyamike: please file it", attachments=[("a.pdf", b"%PDF-1")])
        email = self.outbox_to(self.sec, "email")[0]
        self.assertEqual(len(email["attachments"] if isinstance(email["attachments"], list)
                             else __import__("json").loads(email["attachments"])), 1)
        self.assertTrue(self.outbox_to(self.sec, "whatsapp"))


class ApprovalTests(Base):
    def test_transaction_threshold_adds_finance_stage(self):
        self.say(self.sec, "please approve invoice $500 from Acme")  # under the 1,000 threshold
        self.say(self.mgr, "approve")
        self.assertEqual(self.store.get_request(1)["status"], "approved")
        self.say(self.sec, "approve payment of $2,500 to supplier")
        self.say(self.mgr, "approve TXN-2")
        req = self.store.get_request(2)
        self.assertEqual((req["status"], req["approver_id"]), ("pending", self.fin))
        self.say(self.fin, "approve TXN-2")
        self.assertEqual(self.store.get_request(2)["status"], "approved")
        self.assertEqual(len(self.store.get_request(2)["trail"]), 2)

    def test_document_with_attachment_goes_to_manager_with_file(self):
        self.say(self.sec, "please review and approve", subject="Supplier contract",
                 attachments=[("contract.pdf", b"%PDF")])
        req = self.store.get_request(1)
        self.assertEqual((req["kind"], req["approver_id"]), ("document", self.mgr))
        ask = [r for r in self.outbox_to(self.mgr) if "Approval needed" in r["body"]][0]
        self.assertIn("Supplier contract", ask["body"])
        self.assertIn("contract.pdf", ask["attachments"])

    def test_missing_approver_stalls_and_can_resume(self):
        self.store.save_employee(emp_id=self.mgr, name="Grace Phiri", position="Operations Manager",
                                 email="grace@acme.test", manager_id=self.ceo)
        lone = self.store.save_employee(name="Solo Worker", position="Intern", email="solo@acme.test")
        self.store.create_agent(lone, "Operations", template_for("Operations"))
        self.say(lone, "approve payment of $50 to vendor")
        self.assertEqual(self.store.get_request(1)["status"], "stalled")
        self.store.save_employee(emp_id=lone, name="Solo Worker", position="Intern",
                                 email="solo@acme.test", manager_id=self.mgr)
        self.engine.retry_stalled(1)
        self.assertEqual(self.store.get_request(1)["approver_id"], self.mgr)

    def test_unknown_sender_gets_no_reply_and_duplicates_ignored(self):
        before = len(self.store.list_outbox())
        self.engine.handle_inbound(Inbound("email", "stranger@evil.test", "leave tomorrow"))
        self.assertEqual(len(self.store.list_outbox()), before)
        self.say(self.sec, "help", external_id="m1")
        self.say(self.sec, "help", external_id="m1")
        self.assertEqual(len(self.store.list_outbox()), before + 1)

    def test_employee_without_agent_gets_no_reply(self):
        before = len(self.store.list_outbox())
        self.say(self.john1, "I need leave tomorrow")
        self.assertEqual(len(self.store.list_outbox()), before)

    def test_sender_is_checked_against_its_agent(self):
        # A stranger, and an employee with no agent: both stay silent.
        before = len(self.store.list_outbox())
        self.engine.handle_inbound(Inbound("email", "nobody@evil.test", "leave tomorrow"))
        self.store.set_agent_enabled(self.store.agent_for(self.sec)["id"], False)
        self.say(self.sec, "leave tomorrow")
        self.assertEqual(len(self.store.list_outbox()), before)

    def test_a_disabled_workflow_does_nothing(self):
        agent = self.store.agent_for(self.sec)
        flows = agent["workflows"]
        next(w for w in flows if w["id"] == "leave_request")["enabled"] = False
        self.store.set_workflows(agent["id"], flows)
        before = len(self.store.list_outbox())
        self.say(self.sec, "leave tomorrow")
        self.assertEqual(len(self.store.list_outbox()), before)

    def test_the_workflow_is_chosen_by_keywords_and_subject(self):
        agent = self.store.agent_for(self.sec)
        flows = validate_workflows(agent["workflows"] + [{
            "id": "supplier_report", "name": "Supplier report", "intent": "custom",
            "keywords": ["supplier report"],
            "steps": [{"type": "notify", "to": "requester", "text": "{code} report noted"}]}])
        self.store.set_workflows(agent["id"], flows)
        self.say(self.sec, "please send it", subject="Supplier report for December")
        self.assertEqual(self.store.list_requests()[0]["workflow_id"], "supplier_report")

    def test_cancel_and_status(self):
        self.say(self.sec, "leave tomorrow")
        self.say(self.sec, "cancel LV-1")
        self.assertEqual(self.store.get_request(1)["status"], "cancelled")
        self.say(self.sec, "status")
        self.assertIn("LV-1", self.store.list_outbox()[0]["body"])

    def test_stale_collecting_requests_expire(self):
        self.say(self.sec, "I want to take leave")
        from datetime import timedelta
        self.now = NOW + timedelta(hours=2)
        self.assertEqual(self.engine.expire_stale(), 1)
        self.assertEqual(self.store.get_request(1)["status"], "cancelled")

    def test_custom_keyword_workflow(self):
        agent = self.store.agent_for(self.sec)
        flows = validate_workflows(agent["workflows"] + [{
            "id": "visitor_pass", "intent": "custom", "keywords": ["visitor pass"],
            "steps": [{"type": "approve", "approver": "manager:1"},
                      {"type": "notify", "to": "requester", "text": "{code} pass approved"}]}])
        self.store.set_workflows(agent["id"], flows)
        self.say(self.sec, "visitor pass for Mr Tembo on Friday")
        self.assertEqual(self.store.get_request(1)["approver_id"], self.mgr)


class StoreAndWorkflowValidation(Base):
    def test_unique_contacts_and_loops(self):
        with self.assertRaises(ValidationError):
            self.store.save_employee(name="X", position="Y", email="TIYA@acme.test")
        with self.assertRaises(ValidationError):
            self.store.save_employee(name="X", position="Y", phone="00265 888 111 222")
        with self.assertRaises(ValidationError):  # CEO reporting to their own report
            self.store.save_employee(emp_id=self.ceo, name="C", position="D", email="ceo@acme.test",
                                     manager_id=self.sec)
        with self.assertRaises(ValidationError):
            self.store.create_agent(self.sec, "Secretary", template_for("Secretary"))

    def test_remove_employee_promotes_reports_and_blocks_when_busy(self):
        self.say(self.sec, "leave tomorrow")
        with self.assertRaises(ValidationError):
            self.store.remove_employee(self.mgr)
        self.engine.cancel(1)
        self.store.remove_employee(self.mgr)
        self.assertEqual(self.store.get_employee(self.sec)["manager_id"], self.ceo)
        self.assertIsNone(self.store.agent_for(self.mgr))

    def test_bad_workflows_rejected_with_readable_errors(self):
        good = template_for("Secretary")
        bad_cases = [
            [{"id": "x", "intent": "leave_request", "steps": [{"type": "approve", "approver": "boss"}]}],
            [{"id": "x", "intent": "custom", "steps": [{"type": "log"}]}],
            [{"id": "x", "intent": "custom", "keywords": ["k"], "steps": [{"type": "approve", "approver": "manager:1",
              "when": {"field": "salary", "op": "gte", "value": 1}}]}],
            [good[0], good[0]],
        ]
        for case in bad_cases:
            with self.assertRaises(WorkflowError):
                validate_workflows(case)

    def test_every_role_template_is_valid(self):
        for role in ("Secretary", "HR", "Finance", "Manager", "Operations", "Designer", "Lawyer"):
            self.assertTrue(template_for(role))


if __name__ == "__main__":
    unittest.main()
