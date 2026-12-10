import unittest

from app.services import mcp
from app.services.integration_tests import run_test


class HeadersTests(unittest.TestCase):
    def test_a_plain_request_asks_for_json_or_an_event_stream(self):
        headers = mcp.headers()
        self.assertIn("application/json", headers["Accept"])
        self.assertIn("text/event-stream", headers["Accept"])
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertNotIn("Authorization", headers)
        self.assertNotIn(mcp.SESSION_HEADER, headers)

    def test_a_signed_in_request_carries_token_session_and_version(self):
        headers = mcp.headers("Bearer ya29.token", "s-1", "2025-06-18")
        self.assertEqual(headers["Authorization"], "Bearer ya29.token")
        self.assertEqual(headers[mcp.SESSION_HEADER], "s-1")
        self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")


class MessageTests(unittest.TestCase):
    def test_initialize_names_the_client_and_version(self):
        body = mcp.initialize()
        self.assertEqual(body["method"], "initialize")
        self.assertEqual(body["jsonrpc"], "2.0")
        self.assertEqual(body["params"]["clientInfo"]["name"], "OfficeMind")
        self.assertEqual(body["params"]["protocolVersion"], mcp.PROTOCOL_VERSION)

    def test_the_ready_notice_has_no_id(self):
        body = mcp.initialized()
        self.assertEqual(body["method"], "notifications/initialized")
        self.assertNotIn("id", body)

    def test_a_tool_call_carries_name_and_arguments(self):
        body = mcp.call_tool("get_values", {"spreadsheet_id": "abc"})
        self.assertEqual(body["params"], {"name": "get_values",
                                          "arguments": {"spreadsheet_id": "abc"}})


class AnswerTests(unittest.TestCase):
    def test_the_session_id_is_read_from_the_header(self):
        answer = {"headers": {"Mcp-Session-Id": "s-9"}}
        self.assertEqual(mcp.session_from(answer), "s-9")
        self.assertEqual(mcp.session_from({}), "")

    def test_the_agreed_version_comes_from_the_answer(self):
        answer = {"body": {"result": {"protocolVersion": "2025-03-26"}}}
        self.assertEqual(mcp.version_from(answer), "2025-03-26")
        self.assertEqual(mcp.version_from({}), mcp.PROTOCOL_VERSION)

    def test_tool_names_are_listed(self):
        body = {"result": {"tools": [{"name": "get_values"}, {"name": "append_values"},
                                     {"description": "no name"}]}}
        self.assertEqual(mcp.tool_names(body), ["get_values", "append_values"])
        self.assertEqual(mcp.tool_names("not json"), [])

    def test_an_event_stream_answer_is_read(self):
        text = ("event: message\n"
                'data: {"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}\n\n')
        events = mcp.sse_payloads(text)
        self.assertEqual(events[0]["id"], 1)

    def test_a_broken_event_is_skipped(self):
        text = "data: {oops\n\ndata: {\"id\": 2}\n\n"
        self.assertEqual([event.get("id") for event in mcp.sse_payloads(text)], [2])

    def test_arguments_must_be_a_json_object(self):
        self.assertEqual(mcp.tool_arguments('{"a": 1}'), {"a": 1})
        self.assertEqual(mcp.tool_arguments(""), {})
        for bad in ("[1, 2]", "{oops"):
            with self.subTest(text=bad):
                with self.assertRaises(ValueError):
                    mcp.tool_arguments(bad)


class SessionTransport:
    """Answers initialize with a session id, then answers with a tool list."""

    def __init__(self):
        self.calls = []

    def __call__(self, call):
        self.calls.append(call)
        if len(self.calls) == 1:
            return {"status": 200, "headers": {"mcp-session-id": "s-1"},
                    "body": {"jsonrpc": "2.0", "id": 1,
                             "result": {"protocolVersion": "2025-06-18"}}}
        return {"status": 200, "body": {"jsonrpc": "2.0", "id": 2,
                                        "result": {"tools": [{"name": "get_values"}]}}}


class SessionTests(unittest.TestCase):
    def test_a_tool_request_repeats_the_session_id(self):
        transport = SessionTransport()
        result = run_test("MCP server", {"url": "https://sheetsmcp.googleapis.com/mcp/v1"},
                          "tools", {}, transport=transport)
        self.assertTrue(result["ok"], result)
        self.assertEqual([call["body"]["method"] for call in transport.calls],
                         ["initialize", "notifications/initialized", "tools/list"])
        for call in transport.calls[1:]:
            self.assertEqual(call["headers"][mcp.SESSION_HEADER], "s-1")
            self.assertEqual(call["headers"]["MCP-Protocol-Version"], "2025-06-18")
        self.assertIn("1 tools: get_values", result["steps"][-1]["detail"])


if __name__ == "__main__":
    unittest.main()
