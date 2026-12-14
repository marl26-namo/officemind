"""The local API of the service: one writer, one lock, one token."""
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.services import service_api
from app.services.approvals import APPROVED, ApprovalStore
from service_main import Service


class Folder:
    """The parts of a workspace the service needs before it opens the data."""

    def __init__(self, root):
        self.path = Path(root)

    def folder(self, name):
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_json(self, relative, data):
        target = self.path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def read_json(self, relative, default=None):
        target = self.path / relative
        if not target.exists():
            return default
        return json.loads(target.read_text(encoding="utf-8"))

    def flow_stems(self):
        return []


class ServiceApiTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.workspace = Folder(self.root.name)
        self.service = Service(self.workspace, port=0, interval=3600)
        self.assertTrue(self.service.start(), self.service.error)
        self.client = service_api.ServiceClient(self.workspace, port=self.service.port)

    def tearDown(self):
        self.service.stop()
        self.root.cleanup()

    def _get(self, path, token=""):
        request = urllib.request.Request(f"http://127.0.0.1:{self.service.port}{path}")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:  # noqa: S310
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_health_is_open_and_status_needs_the_token(self):
        self.assertEqual(self._get("/api/health")[0], 200)
        self.assertEqual(self._get("/api/status")[0], 401)
        code, data = self._get("/api/status", self.service.token)
        self.assertEqual(code, 200)
        self.assertEqual(data["workspace"], str(self.workspace.path))
        self.assertTrue(data["ok"])

    def test_the_client_reads_status_and_unknown_routes_are_404(self):
        self.assertEqual(self.client.status()["pid"], self.service.status()["pid"])
        with self.assertRaises(service_api.ServiceError):
            self.client._call("GET", "no-such-route")       # noqa: SLF001 - the point
        self.assertIn("Wrong service token",
                      self.service.handle("GET", "/api/status", {}, None, "wrong")[1]["error"])

    def test_a_second_service_is_refused(self):
        second = Service(self.workspace, port=0, interval=3600)
        try:
            self.assertFalse(second.start())
            self.assertIn("already running", second.error)
        finally:
            second.stop()
        # The refused service must not have removed the first one's lock.
        self.assertEqual(service_api.read_lock(self.workspace)["port"], self.service.port)

    def test_decide_through_the_api(self):
        store = ApprovalStore(self.workspace)
        record = store.create(flow_id="flow_1", flow_name="Report",
                              run_id="run_1", node_id="n1",
                              config={"approvers": ["ag_finance"], "mode": "Any one approver"})
        waiting = self.client.approvals()
        self.assertEqual([item["id"] for item in waiting], [record["id"]])
        self.client.decide(record["id"], True, "Looks right")
        saved = store.store.get(record["id"])
        self.assertEqual(saved["status"], APPROVED)
        self.assertEqual(saved["comment"], "Looks right")
        self.assertEqual(self.client.approvals(), [])

    def test_a_decided_request_cannot_be_decided_again(self):
        store = ApprovalStore(self.workspace)
        record = store.create(flow_id="flow_1", flow_name="Report",
                              run_id="run_1", node_id="n1",
                              config={"approvers": ["ag_finance"], "mode": "Any one approver"})
        self.client.decide(record["id"], True)
        with self.assertRaises(service_api.ServiceError):
            self.client.decide(record["id"], False)

    def test_stop_releases_the_lock(self):
        self.service.stop()
        self.assertFalse(service_api.read_lock(self.workspace))
        self.assertIsNone(service_api.running_service(self.workspace))


if __name__ == "__main__":
    unittest.main()
