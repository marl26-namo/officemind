"""The online approvals through the web API: table definition, rows and the log."""
import json
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from app.services import approval_online, approval_schema, approval_sync
from app.services.approval_sync import ApprovalLog


class FakeWorkspace:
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
        return json.loads(target.read_text(encoding="utf-8")) if target.exists() else default

    def flow_stems(self):
        return []


class _Api(BaseHTTPRequestHandler):
    """A stand-in for the Next.js project in web/, with the same routes."""

    def log_message(self, *_args):
        pass

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}") if length else {}

    def _send(self, data, status=200):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _key(self):
        return self.headers.get("Authorization") == "Bearer k"

    def do_GET(self):
        if not self._key():
            return self._send({"error": "Wrong API key"}, 401)
        state = self.server.state
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self._send({"ok": True})
        parts = path.split("/")
        if len(parts) >= 4 and parts[2] == "tables":
            name = parts[3]
            if len(parts) == 4:
                return self._send({"exists": name in state["tables"], "name": name,
                                   "columns": ["id"], "missing": []})
            if path.endswith("/rows") and name in state["tables"]:
                return self._send({"rows": [{"row_id": i + 1, "data": row}
                                            for i, row in enumerate(state["rows"][name])]})
        if path == "/api/approvals":
            return self._send({"votes": []})
        return self._send({"error": "not found"}, 404)

    def do_POST(self):
        if not self._key():
            return self._send({"error": "Wrong API key"}, 401)
        state = self.server.state
        path = self.path.split("?")[0]
        body = self._body()
        if path == "/api/tables":
            state["tables"][body["name"]] = body.get("columns") or []
            state["rows"].setdefault(body["name"], [])
            return self._send({"ok": True, "created": True, "name": body["name"]})
        if path == "/api/approvals":
            return self._send({"links": {e: "https://app.test/a/t" for e in body["emails"]}})
        parts = path.split("/")
        if len(parts) == 5 and parts[2] == "tables" and parts[4] == "rows":
            state["rows"].setdefault(parts[3], []).append(body["data"])
            return self._send({"ok": True, "saved": 1})
        return self._send({"error": "not found"}, 404)

    def do_PATCH(self):
        if not self._key():
            return self._send({"error": "Wrong API key"}, 401)
        self._body()
        self._send({"ok": True})


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class OnlineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FakeWorkspace(self.tmp.name)
        self.server = HTTPServer(("127.0.0.1", free_port()), _Api)
        self.server.state = {"tables": {}, "rows": {}}
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.workspace.write_json("settings/approval_online.json",
                                  {"api_key": "k", "url": "https://app.test"})

    def test_only_an_https_address_is_online(self):
        self.assertTrue(approval_online.is_online("https://app.vercel.app"))
        self.assertFalse(approval_online.is_online("http://127.0.0.1:8788"))
        self.assertFalse(approval_online.is_online(""))
        self.assertEqual(approval_online.base_url(self.workspace), "https://app.test")

    def test_the_key_is_needed(self):
        self.workspace.write_json("settings/approval_online.json", {})
        with self.assertRaises(RuntimeError):
            approval_online.request(self.workspace, self.base, "GET", "health")

    def test_a_definition_is_kept_and_pushed(self):
        schema = approval_schema.load(self.workspace)
        self.assertEqual(schema["name"], approval_schema.DEFAULT_TABLE)
        self.assertEqual(schema["columns"][0]["name"], "id")
        saved = approval_schema.save(self.workspace, {
            "name": "purchase_log",
            "columns": approval_schema.parse_columns("id:text, item:text, amount:number")})
        self.assertEqual(approval_schema.columns_text(saved), "id:text, item:text, amount:number")
        answer = approval_schema.define(self.workspace, self.base, saved)
        self.assertTrue(answer["created"])
        self.assertIn("purchase_log", self.server.state["tables"])
        self.assertTrue(approval_schema.check(self.workspace, self.base, saved)["exists"])

    def test_a_bad_column_type_is_refused(self):
        with self.assertRaises(approval_schema.SchemaError):
            approval_schema.save(self.workspace, {"name": "t1",
                                                  "columns": [{"name": "id", "type": "money"}]})

    def test_a_row_goes_to_the_online_table_and_back_to_the_log(self):
        schema = approval_schema.save(self.workspace, {
            "name": "officemind_approvals",
            "columns": approval_schema.parse_columns("id:text, title:text")})
        approval_schema.define(self.workspace, self.base, schema)
        approval_schema.push_row(self.workspace, self.base,
                                 {"id": "ap-1", "title": "New laptop"}, schema)
        self.assertEqual(self.server.state["rows"]["officemind_approvals"][0]["id"], "ap-1")
        found = approval_schema.rows(self.workspace, self.base, schema=schema)
        self.assertEqual(found[0]["data"]["title"], "New laptop")

    def test_sync_reports_a_missing_table_and_logs_the_rows(self):
        log = ApprovalLog(self.workspace)
        report = approval_sync.sync(self.workspace, self.base, log)
        self.assertFalse(report["checked"])
        self.assertEqual(report["pushed"], 0)
        self.assertIn("officemind_approvals", report["table"])

        schema = approval_schema.save(self.workspace, approval_schema.default_schema())
        approval_schema.define(self.workspace, self.base, schema)
        approval_schema.push_row(self.workspace, self.base,
                                 {"id": "ap-2", "title": "Camera", "status": "pending"}, schema)
        report = approval_sync.sync(self.workspace, self.base, log)
        self.assertTrue(report["checked"])
        self.assertEqual(report["pulled"], 1)
        self.assertEqual(log.get("ap-2")["title"], "Camera")
        self.assertEqual(log.get("ap-2")["source"], "online")


if __name__ == "__main__":
    unittest.main()
