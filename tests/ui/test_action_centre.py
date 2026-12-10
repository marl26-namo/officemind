import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.services.workspace import Workspace
from app.ui.integration_hub import bind_workspace
from app.ui.ops_hub import OpsHub
from app.ui.pages.action_centre import ActionCentrePage
from app.ui.pages.assistant import OpsPlanWorker
from app.ui.pages.connector_manager import ConnectorDialog, ConnectorManager, GatewayDialog


class ActionCentreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        workspace = Workspace.create(self.folder.name, "Test Org", "password123")
        bind_workspace(workspace)
        self.hub = OpsHub(workspace)
        self.connector = self.hub.service.add_connector(
            "Sage", "HTTP API", {"url": "https://sage.example.test/api"},
            granted=["api:read", "api:write"])
        self.proposal = self.hub.stack.engine.prepare(
            connector_id=self.connector["id"], operation="api.write",
            payload={"invoice": "INV-5"}, expectations={"status": 200},
            requested_by=self.hub.service.employee_id(), reason="Send INV-5")

    def test_page_shows_the_exact_payload_and_authorization_state(self):
        page = ActionCentrePage(self.hub)
        self.addCleanup(page.close)
        page.show()
        self.application.processEvents()
        self.assertEqual(page.table.rowCount(), 1)
        self.assertIn("INV-5", page.payload_view.toPlainText())
        self.assertIn(self.proposal["payload_hash"], page.hash_label.text())
        self.assertIn("Waiting for Sage", page.auth_label.text())
        self.assertTrue(page.record_button.isVisible())
        self.assertTrue(page.simulate_button.isVisible())
        self.assertEqual(page.mode_badge.text(), "Simulation")

    def test_editing_a_connector_saves_its_limits(self):
        dialog = ConnectorDialog(self.hub, existing=self.connector)
        self.addCleanup(dialog.close)
        dialog.per_hour.setValue(7)
        dialog.per_day.setValue(70)
        dialog.payload.setValue(5000)
        dialog._save()
        self.assertIsNotNone(dialog.saved)
        stored = self.hub.stack.registry.get(self.connector["id"])
        self.assertEqual(stored["limits"], {"max_writes_per_hour": 7,
                                           "max_writes_per_day": 70,
                                           "max_payload_bytes": 5000})
        self.assertEqual(stored["granted"], self.connector["granted"])

    def test_simulated_native_approval_completes_the_lifecycle(self):
        page = ActionCentrePage(self.hub)
        self.addCleanup(page.close)
        page.show()
        self.application.processEvents()
        page.simulate_native_approval()
        self.application.processEvents()
        stored = self.hub.stack.store.proposals.get(self.proposal["id"])
        self.assertEqual(stored["status"], "executed")
        self.assertTrue(stored["verification"]["verified"])
        self.assertEqual(len(self.hub.stack.transport.calls), 1)
        self.assertTrue(self.hub.stack.audit.verify())
        self.assertIn("Verification: passed", page.result_label.text())
        self.assertIn("native_authorization_recorded", page.audit_label.text())

    def test_hub_imports_apps_as_read_only_connectors(self):
        record = bind_workspace(self.hub.workspace).add_custom(
            "Pastel", "REST API", "", {"url": "https://pastel.example.test/v1"})
        result = self.hub.sync(announce=False)
        self.assertEqual(len(result["added"]), 1)
        found = next(c for c in self.hub.stack.registry.list()
                     if c["source_integration"] == record["id"])
        self.assertEqual(found["granted"], ["api:read"])

    def test_assistant_worker_prepares_and_runs_a_read(self):
        seen = []
        worker = OpsPlanWorker(self.hub, "read invoices in Sage")
        worker.planned.connect(seen.append)
        worker.run()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["status"], "executed")
        self.assertEqual(seen[0]["proposal"]["operation"], "api.read")
        self.assertEqual(len(self.hub.stack.transport.calls), 1)


class ConnectorManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        workspace = Workspace.create(self.folder.name, "Test Org", "password123")
        bind_workspace(workspace)
        self.hub = OpsHub(workspace)
        self.hub.service.add_connector(
            "Sage", "HTTP API", {"url": "https://sage.example.test/api"},
            granted=["api:read"])
        self.hub.service.add_connector(
            "Files", "Files and workbooks", {"root": "C:/Finance"},
            granted=["files:read"])

    def test_manager_lists_connectors_with_health_and_permissions(self):
        manager = ConnectorManager(self.hub)
        self.addCleanup(manager.close)
        manager.show()
        self.application.processEvents()
        self.assertEqual(len(manager._cards), 2)
        self.assertEqual(manager.banner_title.text(), "Simulation mode")
        self.assertEqual(manager.count_label.text(), "2 connectors")
        self.assertIn("Simulation", manager.banner_note.text())

    def test_simulation_test_result_is_marked_as_simulated(self):
        connector = self.hub.stack.registry.list()[0]
        result = self.hub.stack.test_connector(connector["id"])
        self.assertTrue(result["ok"])
        self.assertIn("Simulation", result["detail"])
        self.assertEqual(self.hub.stack.registry.get(connector["id"])["status"], "connected")

    def test_dialog_saves_a_connector_with_its_permissions_and_limits(self):
        dialog = ConnectorDialog(self.hub)
        self.addCleanup(dialog.deleteLater)
        dialog.name.setText("Bank")
        dialog.kind.setCurrentIndex(dialog.kind.findData("Payments"))
        dialog.config_inputs["provider"].setText("Example Bank")
        dialog.permission_checks["payments:read"].setChecked(True)
        dialog.per_hour.setValue(5)
        dialog._save()
        self.assertIsNotNone(dialog.saved)
        saved = self.hub.stack.registry.get(dialog.saved["id"])
        self.assertEqual(saved["kind"], "Payments")
        self.assertEqual(saved["granted"], ["payments:read"])
        self.assertEqual(saved["limits"]["max_writes_per_hour"], 5)

    def test_gateway_dialog_requires_an_address_for_live_mode(self):
        dialog = GatewayDialog(self.hub)
        self.addCleanup(dialog.deleteLater)
        dialog.simulate.setChecked(False)
        dialog._save()
        self.assertTrue(dialog.error.isVisible() or dialog.error.text())
        self.assertTrue(self.hub.stack.simulated)
        dialog.url.setText("https://sign.example.test")
        dialog._save()
        self.assertFalse(self.hub.stack.simulated)
        self.assertTrue(self.hub.stack.sign.production_ready)
        self.hub.service.set_mode(simulated=True)
        self.assertTrue(self.hub.stack.simulated)


if __name__ == "__main__":
    unittest.main()
