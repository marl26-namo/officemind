import json
import unittest

from app.automation.integrations import IntegrationExecutor, default_registry
from app.pieces import Piece, PieceRegistry, Property, default_piece_registry
from app.pieces.core import Action, Piece as BasePiece, Trigger


class RegistryTests(unittest.TestCase):
    def test_the_mcp_pieces_are_found(self):
        keys = default_piece_registry().keys()
        self.assertIn("mcp_client", keys)
        self.assertIn("mcp_server", keys)

    def test_a_piece_needs_a_key_and_a_name(self):
        registry = PieceRegistry()
        with self.assertRaises(ValueError):
            registry.register(BasePiece())
        piece = BasePiece()
        piece.key, piece.name = "x", "X"
        registry.register(piece)
        self.assertTrue(registry.known("x"))


class PropTests(unittest.TestCase):
    def test_a_short_text_becomes_a_text_field(self):
        field = Property.ShortText("Server URL", required=True).field()
        self.assertEqual(field.key, "server_url")
        self.assertEqual(field.label, "Server URL")
        self.assertEqual(field.kind, "text")
        self.assertTrue(field.required)

    def test_unknown_kinds_fall_back_to_text(self):
        self.assertEqual(Property.StaticDropdown("Auth", ("None", "Bearer token")).field().kind,
                         "select")


class PieceDefinitionTests(unittest.TestCase):
    def test_the_mcp_client_declares_its_actions_and_sign_in(self):
        piece = default_piece_registry().get("mcp_client")
        self.assertEqual([a.name for a in piece.actions()],
                         ["start_session", "list_tools", "call_tool"])
        self.assertEqual(piece.connection_type, "MCP server")
        self.assertEqual([p.key for p in piece.auth.props()][:1], ["url"])

    def test_a_trigger_is_declared_with_its_inputs(self):
        piece = default_piece_registry().get("mcp_server")
        trigger = piece.triggers()[0]
        self.assertEqual(trigger.name, "mcp_tool_call")
        self.assertEqual(trigger.type, "webhook")
        self.assertIsInstance(trigger.spec(), object)

    def test_a_working_piece_is_published_to_the_engine(self):
        registry = default_registry()
        self.assertTrue(registry.known("mcp_client"))
        self.assertFalse(registry.known("mcp_server"))
        action = registry.get("mcp_client").action("call_tool")
        self.assertEqual([f.key for f in action.inputs], ["tool", "arguments"])


class FakeMcpServer:
    """initialize -> session id, then a tool list or a tool answer."""

    def __init__(self):
        self.calls = []

    def __call__(self, call):
        self.calls.append(call)
        body = call.get("body") or {}
        if isinstance(body, str):
            body = json.loads(body or "{}")
            call["body"] = body
        method = body.get("method")
        if method == "initialize":
            return {"status": 200, "headers": {"Mcp-Session-Id": "s-1"},
                    "body": {"jsonrpc": "2.0", "id": 1,
                             "result": {"protocolVersion": "2025-06-18",
                                        "serverInfo": {"name": "sheets"}}}}
        if method == "notifications/initialized":
            return {"status": 202, "body": ""}
        if method == "tools/list":
            return {"status": 200, "body": {"jsonrpc": "2.0", "id": 2,
                                            "result": {"tools": [{"name": "get_values"},
                                                                 {"name": "append_values"}]}}}
        return {"status": 200, "body": {"jsonrpc": "2.0", "id": 2,
                                        "result": {"content": [{"type": "text", "text": "ok"}]}}}


class McpClientTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeMcpServer()
        self.executor = IntegrationExecutor(transport=self.server)
        self.credentials = {"url": "https://mcp.example.test/v1"}

    def test_call_tool_opens_a_session_and_repeats_its_id(self):
        result = self.executor.run("mcp_client", "call_tool",
                                   {"tool": "get_values", "arguments": '{"range": "A1"}'},
                                   self.credentials)
        self.assertTrue(result.ok)
        methods = [(c["body"] or {}).get("method") for c in self.server.calls]
        self.assertEqual(methods, ["initialize", "notifications/initialized", "tools/call"])
        for call in self.server.calls[1:]:
            self.assertEqual(call["headers"]["Mcp-Session-Id"], "s-1")
        sent = self.server.calls[-1]["body"]["params"]
        self.assertEqual(sent["name"], "get_values")
        self.assertEqual(sent["arguments"], {"range": "A1"})

    def test_list_tools_returns_the_names(self):
        result = self.executor.run("mcp_client", "list_tools", {}, self.credentials)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["names"], ["get_values", "append_values"])
        self.assertEqual(result.data["count"], 2)

    def test_a_bearer_token_is_sent(self):
        self.executor.run("mcp_client", "start_session", {},
                          {**self.credentials, "auth": "Bearer token", "token": "abc"})
        self.assertEqual(self.server.calls[0]["headers"]["Authorization"], "Bearer abc")

    def test_a_missing_url_is_refused(self):
        from app.automation.integrations import CredentialError
        with self.assertRaises(CredentialError):
            self.executor.run("mcp_client", "list_tools", {}, {})


class Recorder:
    """Records every request and answers with one fixed body."""

    def __init__(self, body, status=200):
        self.body, self.status, self.calls = body, status, []

    def __call__(self, call):
        self.calls.append(call)
        return {"status": self.status, "body": self.body, "headers": {}}


class SlackTests(unittest.TestCase):
    def setUp(self):
        self.api = Recorder({"ok": True, "ts": "1700000000.000100", "channel": "C1"})
        self.executor = IntegrationExecutor(transport=self.api)

    def test_send_message_posts_to_chat_post_message(self):
        result = self.executor.run("slack", "send_message",
                                   {"channel": "#general", "text": "hello"},
                                   {"token": "xoxb-1"})
        self.assertTrue(result.ok)
        call = self.api.calls[0]
        self.assertEqual(call["url"], "https://slack.com/api/chat.postMessage")
        self.assertEqual(call["headers"]["Authorization"], "Bearer xoxb-1")
        self.assertEqual(json.loads(call["body"]), {"channel": "#general", "text": "hello"})

    def test_a_slack_error_is_reported(self):
        from app.automation.integrations import ServiceError
        api = Recorder({"ok": False, "error": "channel_not_found"})
        executor = IntegrationExecutor(transport=api)
        with self.assertRaises(ServiceError) as caught:
            executor.run("slack", "send_message",
                         {"channel": "#missing", "text": "hello"}, {"token": "x"})
        self.assertIn("channel_not_found", str(caught.exception))


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.api = Recorder({"number": 7, "html_url": "https://github.com/o/r/issues/7",
                             "state": "open", "title": "Bug"})
        self.executor = IntegrationExecutor(transport=self.api)

    def test_create_issue_uses_the_repository_path(self):
        result = self.executor.run("github", "create_issue",
                                   {"owner": "acme", "repo": "shop", "title": "Bug"},
                                   {"token": "ghp_1"})
        self.assertTrue(result.ok)
        self.assertEqual(result.data["number"], 7)
        call = self.api.calls[0]
        self.assertEqual(call["url"], "https://api.github.com/repos/acme/shop/issues")
        self.assertEqual(call["headers"]["Authorization"], "Bearer ghp_1")
        self.assertEqual(call["headers"]["X-GitHub-Api-Version"], "2022-11-28")
        self.assertEqual(json.loads(call["body"])["title"], "Bug")

    def test_list_issues_reads_the_state(self):
        api = Recorder([{"number": 1, "title": "One", "state": "open"},
                        {"number": 2, "title": "A pull request", "pull_request": {}}])
        result = IntegrationExecutor(transport=api).run(
            "github", "list_issues", {"owner": "a", "repo": "b"}, {"token": "t"})
        self.assertEqual(result.data["count"], 1)
        self.assertEqual(result.data["issues"][0]["number"], 1)


class NotionTests(unittest.TestCase):
    def setUp(self):
        self.api = Recorder({"id": "page-1", "url": "https://notion.so/page-1"})
        self.executor = IntegrationExecutor(transport=self.api)

    def test_create_page_sends_the_version_and_the_title(self):
        result = self.executor.run("notion", "create_page",
                                   {"parent_id": "parent-1", "title": "Weekly notes"},
                                   {"token": "secret_1"})
        self.assertTrue(result.ok)
        call = self.api.calls[0]
        self.assertEqual(call["url"], "https://api.notion.com/v1/pages")
        self.assertEqual(call["headers"]["Notion-Version"], "2022-06-28")
        body = json.loads(call["body"])
        self.assertEqual(body["parent"], {"page_id": "parent-1"})
        self.assertEqual(body["properties"]["title"]["title"][0]["text"]["content"],
                         "Weekly notes")

    def test_a_database_page_needs_its_properties(self):
        from app.automation.integrations.base import ActionError
        with self.assertRaises(ActionError):
            self.executor.run("notion", "create_page",
                              {"parent": "Database", "parent_id": "db-1",
                               "properties": "{}"}, {"token": "secret_1"})
        self.assertEqual(self.api.calls, [])

    def test_query_database_sends_the_filter(self):
        api = Recorder({"results": [{"id": "p1", "url": "u"}], "has_more": False})
        result = IntegrationExecutor(transport=api).run(
            "notion", "query_database",
            {"database_id": "db-1", "filter": '{"property": "Done", "checkbox": {"equals": true}}'},
            {"token": "secret_1"})
        self.assertEqual(result.data["count"], 1)
        sent = json.loads(api.calls[0]["body"])
        self.assertEqual(sent["filter"]["property"], "Done")


if __name__ == "__main__":
    unittest.main()
