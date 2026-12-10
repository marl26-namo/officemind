"""End-to-end lifecycle through the application service, with simulated systems.

These tests use only simulations: a local transport stands in for the target
system and a simulated native sign-in stands in for its approval. They prove the
wiring, not a production integration.
"""
import json
import tempfile
import unittest

from app.ops.store import RESERVED_BUSINESS_FOLDERS
from app.services.integrations import IntegrationStore, WorkspaceJson
from app.services.ops_service import OpsService, SIMULATION_NOTE
from app.services.workspace import Workspace


def planner(answer):
    return lambda prompt: json.dumps(answer)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.workspace = Workspace.create(self.folder.name, "Test Org", "password123")
        integrations = IntegrationStore(WorkspaceJson(self.workspace, "integrations/custom.json"))
        self.integration = integrations.add(
            "Sage", "REST API", "Finance system",
            {"url": "https://sage.example.test/api", "method": "POST"})
        self.service = OpsService(self.workspace)
        self.stack = self.service.stack

    def connector(self, grant_write=False):
        self.service.import_integrations([self.integration])
        connector = self.stack.registry.list()[0]
        granted = ["api:read", "api:write"] if grant_write else ["api:read"]
        return self.service.update_connector(connector["id"], granted=granted)

    def test_every_service_starts_in_clearly_marked_simulation(self):
        self.assertTrue(self.stack.simulated)
        self.assertEqual(self.stack.notes, [SIMULATION_NOTE])
        self.assertFalse(self.stack.sign.production_ready)

    def test_read_instruction_runs_and_is_verified(self):
        connector = self.connector()
        self.stack.runtime.generate = planner({
            "connector_id": connector["id"], "operation": "api.read", "record": "invoices",
            "payload": {"path": "/invoices"}, "expectations": {"status": 200}})
        result = self.stack.runtime.handle("list invoices in Sage",
                                           employee_id="clerk@example.test")
        self.assertEqual(result["status"], "executed")
        self.assertTrue(result["proposal"]["verification"]["verified"])
        self.assertEqual(len(self.stack.transport.calls), 1)
        self.assertTrue(self.stack.audit.verify())

    def test_complete_write_lifecycle_with_native_authorization(self):
        connector = self.connector(grant_write=True)
        self.stack.runtime.generate = planner({
            "connector_id": connector["id"], "operation": "api.write", "record": "INV-5",
            "payload": {"invoice": "INV-5"}, "expectations": {"status": 200},
            "reason": "Send invoice INV-5"})
        waiting = self.stack.runtime.handle("send invoice INV-5 in Sage",
                                            employee_id="clerk@example.test")
        self.assertEqual(waiting["status"], "awaiting_native_authorization")
        proposal = waiting["proposal"]
        self.assertTrue(proposal["interaction"]["url"])
        self.assertEqual(self.stack.transport.calls, [])

        reference = self.service.simulate_approval(proposal)
        self.assertTrue(reference.startswith("nref_"))
        done = self.stack.runtime.finish(proposal["id"], reference,
                                         employee_id="clerk@example.test")
        self.assertEqual(done["status"], "executed")
        self.assertTrue(done["verification"]["verified"])
        self.assertEqual(len(self.stack.transport.calls), 1)

        stored = self.stack.store.proposals.get(proposal["id"])
        self.assertEqual(stored["authorization"]["decision_source"], "native_system")
        executions = self.stack.store.executions.list()
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0]["proposal_id"], proposal["id"])
        self.assertTrue(self.stack.audit.verify())

    def test_a_write_never_runs_without_a_native_reference(self):
        connector = self.connector(grant_write=True)
        proposal = self.stack.engine.prepare(
            connector_id=connector["id"], operation="api.write",
            payload={"invoice": "INV-9"}, requested_by="clerk@example.test")
        with self.assertRaises(Exception):
            self.stack.engine.execute(proposal["id"])
        self.assertEqual(self.stack.transport.calls, [])

    def test_imported_connectors_are_not_duplicated(self):
        self.service.import_integrations([self.integration])
        again = self.service.import_integrations([self.integration])
        self.assertEqual(again["added"], [])
        self.assertEqual(len(self.stack.registry.list()), 1)
        connector = self.stack.registry.list()[0]
        self.assertEqual(connector["source_integration"], self.integration["id"])
        self.assertEqual(connector["connection_id"], self.integration["id"])

    def test_failed_system_is_queued_and_a_retry_needs_fresh_authorization(self):
        connector = self.connector(grant_write=True)
        proposal = self.stack.engine.prepare(
            connector_id=connector["id"], operation="api.write",
            payload={"invoice": "INV-7"}, requested_by="clerk@example.test")
        reference = self.service.simulate_approval(proposal)
        self.stack.engine.authorize(proposal["id"], reference, employee_id="clerk@example.test")
        self.stack.transport.fail = True
        with self.assertRaises(Exception):
            self.stack.engine.execute(proposal["id"])
        self.assertEqual(len(self.stack.outbox.pending()), 1)
        calls_before = len(self.stack.transport.calls)
        self.stack.transport.fail = False
        result = self.stack.engine.retry_offline()
        self.assertEqual(result["done"], [])
        self.assertEqual(len(result["waiting"]), 1)
        stored = self.stack.store.proposals.get(proposal["id"])
        self.assertEqual(stored["status"], "awaiting_authorization")
        self.assertEqual(len(self.stack.transport.calls), calls_before)
        self.assertTrue(stored["native_request_id"])

    def test_expired_proposals_do_not_run(self):
        connector = self.connector(grant_write=True)
        proposal = self.stack.engine.prepare(
            connector_id=connector["id"], operation="api.write",
            payload={"invoice": "INV-8"}, requested_by="clerk@example.test")
        stored = self.stack.store.proposals.get(proposal["id"])
        stored["expires"] = "2000-01-01T00:00:00+00:00"
        self.stack.store.proposals.put(stored)
        self.assertEqual(self.stack.engine.expire_stale(), 1)
        self.assertEqual(self.stack.store.proposals.get(proposal["id"])["status"], "expired")

    def test_business_record_folders_are_refused(self):
        for name in RESERVED_BUSINESS_FOLDERS:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self.stack.store.folder(name)


if __name__ == "__main__":
    unittest.main()
