import unittest

from app.ops import ParseError, parse_request
from app.ops.base import SecretInPayload
from app.ops.sign import AuthorizationRejected
from tests.ops.support import Response, Transport, build, native_reference


class ActionEngineTests(unittest.TestCase):
    def test_read_operation_runs_without_authorization(self):
        support = build(Transport([Response(200, {"items": 3, "ok": True})]))
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.read",
            payload={"path": "/invoices"}, requested_by="emp_clerk", record="invoices/2026",
            expectations={"status": 200, "fields": ["items"]})
        self.assertEqual(proposal["status"], "prepared")
        done = support["engine"].execute(proposal["id"])
        self.assertEqual(done["status"], "executed")
        self.assertTrue(done["verification"]["verified"])
        self.assertEqual(len(support["transport"].calls), 1)
        self.assertTrue(support["audit"].verify())

    def test_write_opens_the_native_authorization_step(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-7", "amount": 50}, requested_by="emp_clerk",
            record="INV-7")
        self.assertEqual(proposal["status"], "awaiting_authorization")
        self.assertTrue(proposal["native_request_id"])
        self.assertIn("Sage", proposal["interaction"]["url"])
        with self.assertRaises(Exception):
            support["engine"].execute(proposal["id"])
        self.assertEqual(support["transport"].calls, [])

    def test_native_authorization_runs_the_write_once_and_is_audited(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-7"}, requested_by="emp_clerk", record="INV-7")
        reference = native_reference(support, proposal)
        authorized = support["engine"].authorize(proposal["id"], reference,
                                                 employee_id="emp_clerk")
        self.assertEqual(authorized["status"], "authorized")
        self.assertEqual(authorized["authorization"]["decision_source"], "native_system")
        done = support["engine"].execute(proposal["id"])
        self.assertEqual(done["status"], "executed")
        self.assertEqual(len(support["transport"].calls), 1)
        self.assertTrue(support["audit"].verify())
        actions = [r["action"] for r in support["audit"].list()]
        self.assertIn("native_sign_in_started", actions)
        self.assertIn("native_authorization_recorded", actions)
        self.assertIn("executed", actions)

    def test_officeMind_records_no_roles_or_approval_hierarchy(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-10"}, requested_by="emp_clerk")
        self.assertNotIn("approver_roles", proposal)
        self.assertNotIn("role", proposal["authorization"])
        for name in support["store"]._stores:
            self.assertNotEqual(name, "signatures")

    def test_reference_for_another_payload_is_rejected(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-9", "amount": 100}, requested_by="emp_clerk")
        other = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-9", "amount": 9000}, requested_by="emp_clerk")
        reference = native_reference(support, other)
        with self.assertRaises(AuthorizationRejected):
            support["engine"].authorize(proposal["id"], reference, employee_id="emp_clerk")
        self.assertEqual(support["transport"].calls, [])

    def test_changed_payload_after_authorization_is_rejected(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-9", "amount": 100}, requested_by="emp_clerk")
        reference = native_reference(support, proposal)
        support["engine"].authorize(proposal["id"], reference, employee_id="emp_clerk")
        stored = support["store"].proposals.get(proposal["id"])
        stored["payload"]["amount"] = 9000
        support["store"].proposals.put(stored)
        with self.assertRaises(Exception):
            support["engine"].execute(proposal["id"])
        self.assertEqual(support["transport"].calls, [])
        self.assertEqual(support["store"].proposals.get(proposal["id"])["status"], "rejected")

    def test_secret_in_payload_is_refused_at_prepare(self):
        support = build()
        with self.assertRaises(SecretInPayload):
            support["engine"].prepare(
                connector_id=support["connector"]["id"], operation="api.write",
                payload={"api_key": "sk-live"}, requested_by="emp_clerk")

    def test_each_proposal_names_system_record_operation_and_payload(self):
        support = build()
        proposal = support["engine"].prepare(
            connector_id=support["connector"]["id"], operation="api.write",
            payload={"invoice": "INV-1"}, requested_by="emp_clerk", record="INV-1",
            context={"customer": "Acme"})
        for key in ("target_system", "record", "operation", "payload", "context",
                    "payload_hash", "access"):
            self.assertIn(key, proposal)
        self.assertEqual(proposal["target_system"], "Sage")
        self.assertEqual(proposal["record"], "INV-1")


class ParseTests(unittest.TestCase):
    def test_clear_instruction_becomes_a_proposal_request(self):
        connectors = [{"id": "conn_1", "name": "Sage", "kind": "HTTP API"}]
        parsed = parse_request("read invoices in Sage where customer=Acme", connectors)
        self.assertEqual(parsed["connector_id"], "conn_1")
        self.assertEqual(parsed["access"], "read")
        self.assertEqual(parsed["operation"], "api.read")
        self.assertEqual(parsed["payload"]["customer"], "Acme")

    def test_missing_system_is_reported(self):
        with self.assertRaises(ParseError):
            parse_request("read invoices", [{"id": "c", "name": "Sage", "kind": "HTTP API"}])


if __name__ == "__main__":
    unittest.main()
