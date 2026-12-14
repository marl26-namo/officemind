"""Tests for the Phase 3 integration framework and its first integrations."""
import json
import unittest
from unittest import mock

from app.automation.integrations import (ActionSpec, ConnectionManager, CredentialError,
                                         HttpClient, InputField, Integration, IntegrationError,
                                         IntegrationExecutor, IntegrationRegistry,
                                         IntegrationTimeout, ServiceError, default_registry)
from app.automation.integrations.http import HttpClient as Client
from app.automation.integrations.providers import databases
from app.automation import WorkflowExecutor
from app.automation.nodes.registry import default_registry as node_registry
from app.services import node_config as nc


class FakeTransport:
    """A transport that records calls and answers from a small list."""

    def __init__(self, answers=None, handler=None):
        self.calls = []
        self.answers = list(answers or [])
        self.handler = handler

    def __call__(self, call):
        self.calls.append(call)
        if self.handler is not None:
            return self.handler(call)
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return {"status": 200, "body": {"ok": True}, "headers": {}}


def client(transport, retries=0, timeout=30):
    return HttpClient(transport=transport, retries=retries, timeout=timeout)


def executor(transport, retries=0):
    return IntegrationExecutor(http=client(transport, retries=retries))


class DummyIntegration(Integration):
    key = "dummy"
    name = "Dummy"
    description = "A test app."
    connection_type = "REST API"

    def actions(self):
        return (ActionSpec("echo", "Echo", inputs=(
            InputField("text", "Text", required=True),
            InputField("count", "Count", "number", default=1),
        ), save_as="echo"),)

    def validate_credentials(self, credentials):
        return [] if (credentials or {}).get("token") else ["Connect Dummy."]

    def execute(self, action, inputs, context, http):
        return {"text": inputs["text"], "count": inputs["count"]}


class RegistryTests(unittest.TestCase):
    def test_the_installed_integrations_are_here(self):
        keys = default_registry().keys()
        for key in ("gmail", "google_sheets", "google_calendar", "google_drive", "whatsapp",
                    "telegram", "postgresql", "mysql", "rest_api", "airtel_money",
                    "tnm_mpamba", "mcp_client", "slack", "github", "notion"):
            self.assertIn(key, keys)
        self.assertEqual(len(keys), 15)

    def test_every_integration_has_actions_with_inputs_and_outputs(self):
        for integration in default_registry().all():
            actions = integration.actions()
            self.assertTrue(actions, integration.key)
            self.assertTrue(integration.name and integration.description, integration.key)
            for action in actions:
                self.assertTrue(action.key and action.name, integration.key)
                self.assertTrue(action.save_as, integration.key)
                for field in action.inputs:
                    self.assertTrue(field.key and field.label, integration.key)

    def test_an_integration_can_be_added_without_the_engine(self):
        registry = IntegrationRegistry()
        registry.register(DummyIntegration())
        transport = FakeTransport()
        result = IntegrationExecutor(registry=registry, http=client(transport)).run(
            "dummy", "echo", {"text": "hi"}, {"token": "x"})
        self.assertEqual(result.data, {"text": "hi", "count": 1})
        self.assertEqual(transport.calls, [])


class CheckTests(unittest.TestCase):
    def test_unknown_integration_and_action(self):
        with self.assertRaises(IntegrationError):
            executor(FakeTransport()).run("nope", "x", {}, {})
        with self.assertRaises(IntegrationError) as caught:
            executor(FakeTransport()).run("gmail", "nope", {}, {"token": "x"})
        self.assertIn("Send email", str(caught.exception))

    def test_a_required_input_is_checked(self):
        with self.assertRaises(IntegrationError) as caught:
            executor(FakeTransport()).run("gmail", "send", {"to": "a@b.c"}, {"token": "x"})
        self.assertIn("Message", str(caught.exception))

    def test_a_connection_is_checked_before_the_call(self):
        with self.assertRaises(CredentialError):
            executor(FakeTransport()).run("gmail", "send",
                                          {"to": "a@b.c", "body": "hi"}, {})
        with self.assertRaises(CredentialError):
            executor(FakeTransport()).run("postgresql", "query", {"sql": "select 1"}, {})

    def test_a_dry_run_never_calls_the_service(self):
        transport = FakeTransport()
        result = executor(transport).run(
            "gmail", "send", {"to": "a@b.c", "body": "hi"}, {"token": "x"}, dry_run=True)
        self.assertTrue(result.dry_run)
        self.assertEqual(transport.calls, [])
        self.assertIn("not sent", result.note)

    def test_a_bad_json_input_is_reported(self):
        with self.assertRaises(IntegrationError) as caught:
            executor(FakeTransport()).run("google_sheets", "append",
                                          {"range": "A1", "values": "not json"},
                                          {"token": "x", "url": "https://docs.google.com/"
                                                              "spreadsheets/d/SHEET1/edit"})
        self.assertIn("JSON", str(caught.exception))

    def test_connection_manager_reads_a_saved_connection(self):
        class Store:
            def values(self, connection_id):
                return {"token": "abc"} if connection_id == "conn_1" else {}

        manager = ConnectionManager(Store())
        values = manager.credentials(default_registry().get("gmail"), "conn_1")
        self.assertEqual(values["token"], "abc")
        with self.assertRaises(CredentialError):
            manager.credentials(default_registry().get("gmail"), "conn_missing")


class HttpTests(unittest.TestCase):
    def test_a_retry_after_a_busy_answer(self):
        transport = FakeTransport([
            {"status": 503, "body": "busy"},
            {"status": 200, "body": {"ok": True}},
        ])
        answer = client(transport, retries=1).request("GET", "https://example.com")
        self.assertEqual(answer.status, 200)
        self.assertEqual(len(transport.calls), 2)

    def test_a_timeout_is_a_clear_error(self):
        transport = FakeTransport([TimeoutError("slow")])
        with self.assertRaises(IntegrationTimeout):
            client(transport).request("GET", "https://example.com")

    def test_an_error_status_raises_with_the_detail(self):
        transport = FakeTransport([{"status": 400, "body": {"message": "bad amount"}}])
        with self.assertRaises(ServiceError) as caught:
            client(transport).request("POST", "https://example.com", json_body={})
        self.assertIn("bad amount", str(caught.exception))
        self.assertEqual(caught.exception.status, 400)

    def test_a_query_and_a_json_body_are_sent(self):
        transport = FakeTransport()
        client(transport).request("POST", "https://example.com/items",
                                  params={"page": 2, "empty": ""},
                                  headers={"X-Test": "1"}, json_body={"name": "Ada"})
        call = transport.calls[0]
        self.assertIn("page=2", call["url"])
        self.assertNotIn("empty=", call["url"])
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["headers"]["X-Test"], "1")
        self.assertEqual(json.loads(call["body"]), {"name": "Ada"})


class GmailTests(unittest.TestCase):
    def test_send_builds_a_message(self):
        transport = FakeTransport([{"status": 200, "body": {"id": "m1", "threadId": "t1"}}])
        result = executor(transport).run(
            "gmail", "send", {"to": "ann@example.com", "subject": "Hi", "body": "Hello"},
            {"token": "tok"})
        self.assertEqual(result.data["id"], "m1")
        call = transport.calls[0]
        self.assertIn("/gmail/v1/users/me/messages/send", call["url"])
        self.assertEqual(call["headers"]["Authorization"], "Bearer tok")
        self.assertIn("raw", json.loads(call["body"]))

    def test_search_lists_and_reads_headers(self):
        transport = FakeTransport(handler=lambda call: (
            {"status": 200, "body": {"messages": [{"id": "m1"}]}}
            if call["method"] == "GET" and "format=" not in call["url"]
            else {"status": 200, "body": {"id": "m1", "snippet": "hello", "payload": {
                "headers": [{"name": "Subject", "value": "Report"},
                            {"name": "From", "value": "ann@example.com"}]}}}))
        result = executor(transport).run(
            "gmail", "search", {"query": "subject:Report", "limit": 1}, {"token": "tok"})
        self.assertEqual(result.data["messages"][0]["subject"], "Report")
        self.assertEqual(result.data["messages"][0]["from"], "ann@example.com")
        self.assertIn("q=subject", transport.calls[0]["url"])


class SheetsTests(unittest.TestCase):
    CREDS = {"token": "tok",
             "url": "https://docs.google.com/spreadsheets/d/SHEET123/edit"}

    def test_read_uses_the_saved_sheet_link(self):
        transport = FakeTransport([{"status": 200, "body": {"range": "Sheet1!A1:B2",
                                                             "values": [["a", "b"]]}}])
        result = executor(transport).run("google_sheets", "read",
                                         {"range": "Sheet1!A1:B2"}, self.CREDS)
        self.assertEqual(result.data["values"], [["a", "b"]])
        self.assertIn("/v4/spreadsheets/SHEET123/values/", transport.calls[0]["url"])

    def test_append_writes_the_rows(self):
        transport = FakeTransport([{"status": 200, "body": {"updatedRows": 1}}])
        result = executor(transport).run(
            "google_sheets", "append", {"range": "Sheet1", "values": '[["Ada", 10]]'},
            self.CREDS)
        self.assertEqual(result.data["updated_rows"], 1)
        call = transport.calls[0]
        self.assertIn(":append", call["url"])
        self.assertEqual(json.loads(call["body"]), {"values": [["Ada", 10]]})


class CalendarTests(unittest.TestCase):
    CREDS = {"token": "tok"}

    def test_create_event(self):
        transport = FakeTransport([{"status": 200, "body": {"id": "ev1", "summary": "Meet",
                                                             "start": {"dateTime": "2026-12-11T09:00:00"},
                                                             "end": {"dateTime": "2026-12-11T10:00:00"}}}])
        result = executor(transport).run(
            "google_calendar", "create",
            {"summary": "Meet", "start": "2026-12-11T09:00:00", "end": "2026-12-11T10:00:00"},
            self.CREDS)
        self.assertEqual(result.data["id"], "ev1")
        body = json.loads(transport.calls[0]["body"])
        self.assertEqual(body["start"]["dateTime"], "2026-12-11T09:00:00")

    def test_delete_event(self):
        transport = FakeTransport([{"status": 204, "body": ""}])
        result = executor(transport).run("google_calendar", "delete",
                                         {"event_id": "ev1"}, self.CREDS)
        self.assertEqual(result.data["deleted"], "ev1")
        self.assertEqual(transport.calls[0]["method"], "DELETE")


class DriveTests(unittest.TestCase):
    def test_upload_sends_a_multipart_file(self):
        transport = FakeTransport([{"status": 200, "body": {"id": "f1", "name": "note.txt"}}])
        result = executor(transport).run(
            "google_drive", "upload", {"name": "note.txt", "content": "hello"},
            {"token": "tok"})
        self.assertEqual(result.data["id"], "f1")
        call = transport.calls[0]
        self.assertIn("upload/drive/v3/files", call["url"])
        self.assertIn("multipart/related", call["headers"]["Content-Type"])
        self.assertIn("hello", call["body"])
        self.assertIn('"name": "note.txt"', call["body"])

    def test_search_builds_a_name_query(self):
        transport = FakeTransport([{"status": 200, "body": {"files": [{"id": "f1",
                                                                       "name": "report.pdf"}]}}])
        result = executor(transport).run("google_drive", "search",
                                         {"query": "report", "limit": 5}, {"token": "tok"})
        self.assertEqual(result.data["files"][0]["name"], "report.pdf")
        self.assertIn("name+contains", transport.calls[0]["url"])


class MessagingTests(unittest.TestCase):
    def test_whatsapp_sends_a_text(self):
        transport = FakeTransport([{"status": 200, "body": {"messages": [{"id": "wamid.1"}]}}])
        result = executor(transport).run(
            "whatsapp", "send", {"to": "265888123456", "message": "Hi"},
            {"token": "tok", "sender_id": "1234"})
        self.assertEqual(result.data["message_id"], "wamid.1")
        call = transport.calls[0]
        self.assertIn("graph.facebook.com", call["url"])
        self.assertEqual(json.loads(call["body"])["text"]["body"], "Hi")

    def test_telegram_send_uses_the_bot_and_saved_chat(self):
        transport = FakeTransport([{"status": 200, "body": {"result": {"message_id": 5,
                                                                       "text": "Hi"}}}])
        result = executor(transport).run("telegram", "send", {"text": "Hi"},
                                         {"bot_token": "123:abc", "chat_id": "99"})
        self.assertEqual(result.data["message_id"], 5)
        call = transport.calls[0]
        self.assertIn("/bot123:abc/sendMessage", call["url"])
        self.assertEqual(json.loads(call["body"])["chat_id"], "99")


class RestTests(unittest.TestCase):
    def test_get_adds_auth_and_query(self):
        transport = FakeTransport([{"status": 200, "body": {"items": []}}])
        result = executor(transport).run(
            "rest_api", "get", {"path": "/items", "query": {"page": 2}},
            {"url": "https://api.example.com/v1", "auth": "Bearer token", "token": "tok"})
        self.assertEqual(result.data["status"], 200)
        self.assertEqual(transport.calls[0]["url"], "https://api.example.com/v1/items?page=2")
        self.assertEqual(transport.calls[0]["headers"]["Authorization"], "Bearer tok")

    def test_delete_uses_the_path(self):
        transport = FakeTransport([{"status": 204, "body": ""}])
        executor(transport).run("rest_api", "delete", {"path": "/items/5"},
                                {"url": "https://api.example.com/v1"})
        self.assertEqual(transport.calls[0]["method"], "DELETE")
        self.assertTrue(transport.calls[0]["url"].endswith("/items/5"))


class MobileMoneyTests(unittest.TestCase):
    def test_airtel_collect(self):
        transport = FakeTransport([{"status": 200, "body": {"data": {
            "transaction": {"id": "TX1", "status": "SUCCESS"}}}}])
        result = executor(transport).run(
            "airtel_money", "collect",
            {"amount": 1000, "phone": "0991234567", "reference": "INV-1"},
            {"url": "https://openapi.airtel.africa", "merchant_id": "M1",
             "api_key": "sec", "token": "tok"})
        self.assertEqual(result.data["payment_id"], "TX1")
        call = transport.calls[0]
        self.assertIn("/merchant/v1/payments/", call["url"])
        self.assertEqual(json.loads(call["body"])["transaction"]["amount"], 1000)

    def test_tnm_uses_its_own_paths(self):
        transport = FakeTransport([{"status": 200, "body": {"data": {"id": "P1"}}}])
        executor(transport).run(
            "tnm_mpamba", "payout",
            {"amount": 500, "phone": "0881234567", "reference": "INV-2"},
            {"url": "https://mpamba.example/api", "merchant_id": "M2",
             "api_key": "sec", "token": "tok"})
        self.assertTrue(transport.calls[0]["url"].endswith("/payments/payout"))


class FakeCursor:
    def __init__(self):
        self.description = [("id",), ("name",)]
        self.rowcount = 1
        self.executed = []
        self.closed = False

    def execute(self, sql, params):
        self.executed.append((sql, params))

    def fetchall(self):
        return [(1, "Ada")]

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.closed = False

    def cursor(self):
        return self._cursor

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


class DatabaseTests(unittest.TestCase):
    CREDS = {"connection": "postgresql://user:pass@host:5432/db"}

    def test_query_returns_rows(self):
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        with mock.patch.object(databases, "_connect", return_value=connection):
            result = executor(FakeTransport()).run(
                "postgresql", "query", {"sql": "SELECT * FROM people"}, self.CREDS)
        self.assertEqual(result.data["rows"], [{"id": 1, "name": "Ada"}])
        self.assertTrue(connection.committed)
        self.assertTrue(connection.closed)

    def test_insert_builds_safe_sql(self):
        cursor = FakeCursor()
        with mock.patch.object(databases, "_connect", return_value=FakeConnection(cursor)):
            executor(FakeTransport()).run(
                "mysql", "insert", {"table": "people", "fields": '{"name": "Ada"}'},
                {"connection": "mysql://user:pass@host:3306/db"})
        sql, params = cursor.executed[0]
        self.assertIn('INSERT INTO "people"', sql)
        self.assertEqual(params, ["Ada"])

    def test_update_needs_a_where(self):
        cursor = FakeCursor()
        with mock.patch.object(databases, "_connect", return_value=FakeConnection(cursor)):
            with self.assertRaises(IntegrationError) as caught:
                executor(FakeTransport()).run(
                    "postgresql", "update",
                    {"table": "people", "fields": '{"name": "Ada"}', "where": "{}"},
                    self.CREDS)
        self.assertIn("where", str(caught.exception))

    def test_a_token_that_expired_is_refreshed_once(self):
        transport = FakeTransport([
            {"status": 401, "body": {"error": "expired"}},
            {"status": 200, "body": {"values": [["ok"]]}},
        ])
        sheets = default_registry().get("google_sheets")
        with mock.patch.object(sheets, "refresh_credentials",
                               return_value={"token": "new",
                                             "url": "https://docs.google.com/spreadsheets/d/S1/edit"}):
            result = executor(transport).run(
                "google_sheets", "read", {"range": "A1"},
                {"token": "old", "url": "https://docs.google.com/spreadsheets/d/S1/edit"})
        self.assertEqual(result.data["values"], [["ok"]])
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(transport.calls[1]["headers"]["Authorization"], "Bearer new")


class NodeTests(unittest.TestCase):
    def flow(self, config):
        return {"id": "wf_int", "name": "Integration", "links": {"agent_id": ""},
                "nodes": [{"id": "start", "type": "manual", "name": "Start", "trigger": True,
                           "config": {"sample": []}},
                          {"id": "mail", "type": "gmail", "name": "Gmail", "config": config}],
                "edges": [{"id": "e1", "from": "start", "to": "mail", "port": 0}]}

    def store(self):
        class Store:
            def values(self, connection_id):
                return {"token": "tok"} if connection_id == "conn_1" else {}
        return Store()

    def test_a_gmail_node_is_a_normal_workflow_step(self):
        node = node_registry().resolve("gmail")
        self.assertEqual(type(node).__name__, "IntegrationActionNode")
        config = nc.default_config("gmail")
        config.update(connection_id="conn_1", action="send",
                      inputs={"to": "a@b.c", "body": "Hi"})
        result = WorkflowExecutor(self.flow(config), dry_run=True,
                                  connections=self.store()).run()
        self.assertEqual(result["status"], "success")
        step = result["steps"][-1]
        self.assertEqual(step["type"], "gmail")
        self.assertIn("Test run", step["note"])
        self.assertEqual(step["output"]["sent"]["to"], "a@b.c")

    def test_the_validator_names_a_missing_connection(self):
        config = nc.default_config("gmail")
        config.update(inputs={"to": "a@b.c", "body": "Hi"})
        issues = nc.problems("gmail", config)
        self.assertTrue(any("connection" in text.lower() for text in issues))


if __name__ == "__main__":
    unittest.main()
