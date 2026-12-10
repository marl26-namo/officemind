import unittest

from app.ops import OpsStore, PolicyDenied
from app.ops.store import DraftStore
from tests.ops.support import Transport, build, native_reference


class PolicyTests(unittest.TestCase):
    def test_blocked_operation_is_rejected_before_any_call(self):
        support = build()
        support["policies"].save({"deny_operations": ["api.write"]})
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-2"}, requested_by="emp_clerk")
        self.assertEqual(proposal["status"], "rejected")
        self.assertIn("blocked by policy", proposal["error"])
        self.assertEqual(support["transport"].calls, [])

    def test_a_reason_can_be_required(self):
        support = build()
        support["policies"].save({"require_reason": True})
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.read",
            payload={"path": "/invoices"}, requested_by="emp_clerk")
        self.assertEqual(proposal["status"], "rejected")
        self.assertIn("reason", proposal["error"].lower())

    def test_policy_cannot_switch_off_native_authorization(self):
        support = build()
        with self.assertRaises(PolicyDenied):
            support["policies"].save({"writes_require_native_authorization": False})

    def test_only_a_native_decision_is_accepted(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-4"}, requested_by="emp_clerk")
        refused = support["policies"].accepts_authorization(
            proposal, {"reference": "r1", "decision_source": "officemind"})
        self.assertFalse(refused["ok"])
        other = support["policies"].accepts_authorization(
            proposal, {"reference": "r1", "decision_source": "native_system",
                       "native_system": "Pastel"})
        self.assertFalse(other["ok"])
        accepted = support["policies"].accepts_authorization(
            proposal, {"reference": "r1", "decision_source": "native_system",
                       "native_system": "Sage"})
        self.assertTrue(accepted["ok"])

    def test_audit_chain_detects_tampering(self):
        support = build()
        support["audit"].append("emp_clerk", "read", "invoices", "listed 3 invoices")
        support["audit"].append("emp_clerk", "native_authorization_recorded", "prop_1", "ok")
        self.assertTrue(support["audit"].verify())
        rows = support["store"].audit.list()
        row = rows[0]
        row["detail"] = "edited"
        support["store"].audit.put(row)
        self.assertFalse(support["audit"].verify())


class OfflineTests(unittest.TestCase):
    def test_failed_read_is_queued_and_retried_later(self):
        transport = Transport()
        support = build(transport)
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.read",
            payload={"path": "/invoices"}, requested_by="emp_clerk")
        transport.fail = True
        with self.assertRaises(ConnectionError):
            support["engine"].execute(proposal["id"])
        self.assertEqual(len(support["outbox"].pending()), 1)
        self.assertEqual(support["store"].proposals.get(proposal["id"])["status"], "failed")

        transport.fail = False
        result = support["engine"].retry_offline()
        self.assertEqual(len(result["done"]), 1)
        self.assertEqual(len(support["outbox"].pending()), 0)
        self.assertEqual(support["store"].proposals.get(proposal["id"])["status"], "executed")

    def test_queued_write_needs_a_new_native_authorization(self):
        transport = Transport()
        support = build(transport)
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-3"}, requested_by="emp_clerk")
        reference = native_reference(support, proposal)
        support["engine"].authorize(proposal["id"], reference, employee_id="emp_clerk")
        transport.fail = True
        with self.assertRaises(ConnectionError):
            support["engine"].execute(proposal["id"])
        transport.fail = False
        support["engine"].retry_offline()
        stored = support["store"].proposals.get(proposal["id"])
        self.assertEqual(stored["status"], "awaiting_authorization")
        self.assertTrue(stored["interaction"])
        self.assertEqual(len(transport.calls), 1)   # only the failed first attempt reached the fake


class StoreBoundaryTests(unittest.TestCase):
    def test_business_record_folders_are_refused(self):
        store = OpsStore(None)
        with self.assertRaises(ValueError):
            store.folder("employees")
        with self.assertRaises(ValueError):
            store.folder("payroll")

    def test_there_is_no_authorization_database(self):
        store = OpsStore(None)
        with self.assertRaises(ValueError):
            store.folder("signatures")
        with self.assertRaises(ValueError):
            store.folder("approvals")

    def test_drafts_expire(self):
        support = build()
        draft = support["drafts"].save({"id": "d_1", "note": "working copy"})
        self.assertIsNotNone(support["drafts"].get(draft["id"]))
        support["clock"].advance(hours=2)
        self.assertIsNone(support["drafts"].get(draft["id"]))
        self.assertEqual(DraftStore(support["store"], clock=support["clock"]).purge(), 0)


if __name__ == "__main__":
    unittest.main()
