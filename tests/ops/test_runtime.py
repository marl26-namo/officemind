import json
import unittest

from app.ops import OperationsRuntime, ParseError, plan_request
from app.ops.base import SecretInPayload
from tests.ops.support import Response, Transport, build, native_reference


def planner(answer):
    return lambda prompt: answer if isinstance(answer, str) else json.dumps(answer)


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.support = build()
        self.connectors = self.support["registry"].list()

    def test_ai_plan_is_validated_against_the_connector_catalog(self):
        plan = plan_request(
            "send the invoice", self.connectors,
            planner({"connector_id": self.support["connector"]["id"],
                     "operation": "api.write", "record": "INV-1",
                     "payload": {"invoice": "INV-1"}, "expectations": {"status": 200},
                     "reason": "Send invoice INV-1"}))
        self.assertEqual(plan["operation"], "api.write")
        self.assertEqual(plan["access"], "write")
        self.assertEqual(plan["target_system"], "Sage")

    def test_ai_cannot_invent_an_operation(self):
        with self.assertRaises(ParseError):
            plan_request("send the invoice", self.connectors,
                         planner({"connector_id": self.support["connector"]["id"],
                                  "operation": "sage.pay_everything", "payload": {}}))

    def test_ai_can_report_an_unclear_request(self):
        with self.assertRaises(ParseError):
            plan_request("do the thing", self.connectors,
                         planner({"error": "Name the system and the record."}))

    def test_unreadable_ai_answer_is_reported(self):
        with self.assertRaises(ParseError):
            plan_request("read invoices", self.connectors, planner("not json"))


class RuntimeTests(unittest.TestCase):
    def test_read_flow_runs_end_to_end_and_is_audited(self):
        support = build(Transport([Response(200, {"items": 2, "ok": True})]))
        runtime = OperationsRuntime(
            support["engine"],
            planner({"connector_id": support["connector"]["id"], "operation": "api.read",
                     "record": "invoices", "payload": {"path": "/invoices"},
                     "expectations": {"status": 200, "fields": ["items"]}}))
        result = runtime.handle("list invoices in Sage", employee_id="emp_clerk")
        self.assertEqual(result["status"], "executed")
        self.assertTrue(result["proposal"]["verification"]["verified"])
        self.assertEqual(len(support["transport"].calls), 1)
        self.assertTrue(support["audit"].verify())

    def test_write_flow_stops_at_the_native_system(self):
        support = build()
        runtime = OperationsRuntime(
            support["engine"],
            planner({"connector_id": support["connector"]["id"], "operation": "api.write",
                     "record": "INV-5", "payload": {"invoice": "INV-5"},
                     "reason": "Send INV-5"}))
        waiting = runtime.handle("send invoice INV-5 in Sage", employee_id="emp_clerk")
        self.assertEqual(waiting["status"], "awaiting_native_authorization")
        self.assertIn("Sage", waiting["interaction"]["url"])
        self.assertEqual(support["transport"].calls, [])

        reference = native_reference(support, waiting["proposal"])
        done = runtime.finish(waiting["proposal"]["id"], reference, employee_id="emp_clerk")
        self.assertEqual(done["status"], "executed")
        self.assertEqual(len(support["transport"].calls), 1)

    def test_plan_with_a_secret_is_refused_before_any_call(self):
        support = build()
        runtime = OperationsRuntime(
            support["engine"],
            planner({"connector_id": support["connector"]["id"], "operation": "api.write",
                     "payload": {"invoice": "INV-6", "password": "hunter2"}}))
        with self.assertRaises(SecretInPayload):
            runtime.handle("send invoice INV-6", employee_id="emp_clerk")
        self.assertEqual(support["transport"].calls, [])


if __name__ == "__main__":
    unittest.main()
