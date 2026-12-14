import os
import tempfile
import unittest

from app.services.integration_tests import (
    ACTIONS, PRESETS, actions_for_test, default_action, request_snippet, run_test,
)
from app.services.integrations import INTEGRATION_TYPES


class FakeTransport:
    def __init__(self, status=200, body=None, fail=None):
        self.calls = []
        self.status, self.body, self.fail = status, body, fail

    def __call__(self, call):
        self.calls.append(call)
        if self.fail:
            raise ConnectionError(self.fail)
        return {"status": self.status, "body": self.body if self.body is not None else {"ok": True}}


MOBILE = {"url": "https://api.paychangu.com", "api_key": "sk_live_secret",
          "environment": "Live"}


class ActionsTests(unittest.TestCase):
    def test_every_integration_type_has_a_default_test(self):
        for type_name in INTEGRATION_TYPES:
            with self.subTest(type=type_name):
                actions = actions_for_test(type_name)
                self.assertTrue(actions)
                self.assertIn(default_action(type_name), {a.key for a in actions})

    def test_payment_providers_are_named_in_the_presets(self):
        names = {preset["name"] for preset in PRESETS}
        for expected in ("PayChangu", "Airtel Money", "TNM Mpamba", "IFMIS",
                         "Sage Pastel", "Sage Intacct", "Google Sheets (MCP)",
                         "Google Sheets", "QuickBooks"):
            self.assertIn(expected, names)

    def test_the_google_sheets_mcp_preset_points_at_googles_server(self):
        preset = next(p for p in PRESETS if p["name"] == "Google Sheets (MCP)")
        self.assertEqual(preset["type"], "MCP server")
        self.assertEqual(preset["values"]["url"],
                         "https://sheetsmcp.googleapis.com/mcp/v1")
        self.assertEqual(preset["values"]["auth"], "OAuth")
        self.assertIn("spreadsheets", preset["values"]["scopes"])

    def test_every_preset_type_exists(self):
        for preset in PRESETS:
            self.assertIn(preset["type"], INTEGRATION_TYPES, preset["name"])


class MobileMoneyTests(unittest.TestCase):
    def test_collect_payment_sends_the_inputs_and_the_key(self):
        transport = FakeTransport(body={"status": "success", "data": {"tx_ref": "1"}})
        result = run_test("Mobile money", MOBILE, "collect",
                          {"amount": "2500", "phone": "0991234567", "reference": "INV-9"},
                          transport=transport)
        self.assertTrue(result["ok"], result)
        call = transport.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], "https://api.paychangu.com")
        self.assertEqual(call["body"]["amount"], 2500)
        self.assertEqual(call["body"]["phone"], "0991234567")
        self.assertEqual(call["body"]["reference"], "INV-9")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sk_live_secret")
        self.assertIn("tx_ref", result["answer"])

    def test_the_key_is_never_written_into_a_step(self):
        transport = FakeTransport()
        result = run_test("Mobile money", MOBILE, "collect",
                          {"amount": "1", "phone": "0991", "reference": "A"},
                          transport=transport)
        self.assertNotIn("sk_live_secret", str(result["steps"]))

    def test_a_failed_answer_stops_the_test(self):
        transport = FakeTransport(status=401, body={"detail": "invalid key"})
        result = run_test("Mobile money", MOBILE, "collect",
                          {"amount": "10", "phone": "0991"}, transport=transport)
        self.assertFalse(result["ok"])
        failed = [s for s in result["steps"] if not s["ok"]]
        self.assertEqual(failed[0]["name"], "Send the payment request")
        self.assertEqual(failed[0]["status"], 401)

    def test_missing_settings_are_reported_before_any_call(self):
        transport = FakeTransport()
        result = run_test("Mobile money", {"environment": "Live"}, "collect",
                          {"amount": "10", "phone": "0991"}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("url", result["steps"][-1]["detail"])

    def test_missing_input_is_reported_before_any_call(self):
        transport = FakeTransport()
        result = run_test("Mobile money", MOBILE, "collect",
                          {"amount": "10"}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("Phone number", result["steps"][-1]["detail"])

    def test_status_test_asks_about_the_reference(self):
        transport = FakeTransport()
        run_test("Mobile money", MOBILE, "status", {"reference": "INV-9"}, transport=transport)
        self.assertTrue(transport.calls[0]["url"].endswith("/INV-9"))

    def test_an_unreachable_system_is_reported_not_raised(self):
        transport = FakeTransport(fail="no route to host")
        result = run_test("Mobile money", MOBILE, "balance", {}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertIn("no route to host", result["steps"][-1]["detail"])


INTACCT = {"url": "https://api.intacct.com/ia/xml/xmlgw.phtml", "company_id": "ACME",
           "user_id": "xml@acme", "password": "pw", "sender_id": "SENDER",
           "sender_password": "spw", "environment": "Live"}
INTACCT_OK = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><response><control><status>success"
              "</status></control><operation><result><status>success</status><data><api>"
              "<sessionid>abc123</sessionid></api></data></result></operation></response>")
INTACCT_ERR = ("<?xml version=\"1.0\"?><response><errormessage><error><errorno>XL03000006"
               "</errorno><description>Invalid login</description></error></errormessage></response>")


class SageIntacctTests(unittest.TestCase):
    def test_sign_in_sends_a_login_request_to_the_gateway(self):
        transport = FakeTransport(body=INTACCT_OK)
        result = run_test("Sage Intacct", INTACCT, "session", {}, transport=transport)
        self.assertTrue(result["ok"], result)
        call = transport.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], INTACCT["url"])
        self.assertEqual(call["headers"]["Content-Type"], "application/xml; charset=utf-8")
        self.assertIn("<senderid>SENDER</senderid>", call["body"])
        self.assertIn("<companyid>ACME</companyid>", call["body"])
        self.assertIn("<getAPISession/>", call["body"])
        self.assertIn("abc123", result["answer"])

    def test_read_uses_the_object_and_the_key(self):
        transport = FakeTransport(body=INTACCT_OK)
        result = run_test("Sage Intacct", INTACCT, "read",
                          {"object": "GLACCOUNT", "key": "1000"}, transport=transport)
        self.assertTrue(result["ok"])
        body = transport.calls[0]["body"]
        self.assertIn("<read><object>GLACCOUNT</object><keys>1000</keys>", body)

    def test_query_lists_the_wanted_fields(self):
        transport = FakeTransport(body=INTACCT_OK)
        run_test("Sage Intacct", INTACCT, "query",
                 {"object": "VENDOR", "fields": "VENDORID, NAME"}, transport=transport)
        body = transport.calls[0]["body"]
        self.assertIn("<query><object>VENDOR</object>", body)
        self.assertIn("<field>VENDORID</field><field>NAME</field>", body)

    def test_your_own_function_is_placed_inside_function(self):
        transport = FakeTransport(body=INTACCT_OK)
        xml = "<create><GLACCOUNT><ACCOUNTNO>7000</ACCOUNTNO></GLACCOUNT></create>"
        result = run_test("Sage Intacct", INTACCT, "function", {"function": xml},
                          transport=transport)
        self.assertTrue(result["ok"])
        self.assertIn(xml, transport.calls[0]["body"])

    def test_an_error_in_a_200_answer_marks_the_test_failed(self):
        result = run_test("Sage Intacct", INTACCT, "session", {},
                          transport=FakeTransport(body=INTACCT_ERR))
        self.assertFalse(result["ok"])
        self.assertIn("Invalid login", result["steps"][-1]["detail"])

    def test_a_missing_login_setting_is_reported_before_any_call(self):
        transport = FakeTransport()
        config = {k: v for k, v in INTACCT.items() if k != "sender_password"}
        result = run_test("Sage Intacct", config, "session", {}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("sender_password", result["steps"][-1]["detail"])

    def test_an_empty_function_is_rejected_before_any_call(self):
        transport = FakeTransport()
        result = run_test("Sage Intacct", INTACCT, "function", {"function": "  "},
                          transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("Function XML", result["steps"][-1]["detail"])


SHEETS = {"url": "https://docs.google.com/spreadsheets/d/abc-123_XY/edit#gid=0",
          "client_id": "123-abc.apps.googleusercontent.com", "token": "ya29.token"}


class GoogleSheetsTests(unittest.TestCase):
    def test_a_read_uses_the_spreadsheet_id_and_the_range(self):
        transport = FakeTransport(body={"range": "Sheet1!A1:D20", "values": [["Ada"]]})
        result = run_test("Google Sheets", SHEETS, "read", {"range": "Sheet1!A1:D20"},
                          transport=transport)
        self.assertTrue(result["ok"], result)
        call = transport.calls[0]
        self.assertEqual(call["method"], "GET")
        self.assertEqual(call["url"], "https://sheets.googleapis.com/v4/spreadsheets/"
                                      "abc-123_XY/values/Sheet1%21A1%3AD20?valueInputOption=RAW")
        self.assertEqual(call["headers"]["Authorization"], "Bearer ya29.token")
        self.assertNotIn("ya29.token", str(result["steps"]))

    def test_adding_a_row_posts_the_values(self):
        transport = FakeTransport(body={"updates": {"updatedRows": 1}})
        result = run_test("Google Sheets", SHEETS, "append",
                          {"range": "Sheet1!A1:D20", "values": '["Ada", 10]'},
                          transport=transport)
        self.assertTrue(result["ok"], result)
        call = transport.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertIn(":append", call["url"])
        self.assertEqual(call["body"], {"values": [["Ada", 10]], "majorDimension": "ROWS"})

    def test_the_tabs_are_listed(self):
        transport = FakeTransport(body={"sheets": [{"properties": {"title": "Sheet1"}}]})
        result = run_test("Google Sheets", SHEETS, "tabs", {}, transport=transport)
        self.assertTrue(result["ok"], result)
        self.assertEqual(transport.calls[0]["url"],
                         "https://sheets.googleapis.com/v4/spreadsheets/"
                         "abc-123_XY?fields=sheets.properties")

    def test_a_plain_id_works_in_place_of_a_link(self):
        transport = FakeTransport()
        run_test("Google Sheets", {**SHEETS, "url": "abc-123_XY"}, "tabs", {},
                 transport=transport)
        self.assertIn("/abc-123_XY", transport.calls[0]["url"])

    def test_without_a_sign_in_the_test_asks_for_one(self):
        transport = FakeTransport()
        result = run_test("Google Sheets", {"url": SHEETS["url"]}, "read",
                          {"range": "Sheet1!A1"}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("Sign in with Google", result["steps"][-1]["detail"])

    def test_a_bad_row_is_reported_before_any_call(self):
        transport = FakeTransport()
        result = run_test("Google Sheets", SHEETS, "append",
                          {"range": "Sheet1!A1", "values": "{oops"}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("JSON", result["steps"][-1]["detail"])


class OtherSystemsTests(unittest.TestCase):
    def test_database_checks_the_server_address(self):
        transport = FakeTransport(body="Connected")
        config = {"engine": "PostgreSQL",
                  "connection": "postgresql://user:secret@db.local:5433/finance"}
        result = run_test("Database", config, "connect", {}, transport=transport)
        self.assertTrue(result["ok"], result)
        call = transport.calls[0]
        self.assertEqual((call["kind"], call["host"], call["port"]), ("socket", "db.local", 5433))

    def test_sqlite_checks_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "books.db")
            open(path, "w").close()
            transport = FakeTransport(body="File found")
            result = run_test("Database", {"engine": "SQLite", "connection": path},
                              "connect", {}, transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(transport.calls[0]["kind"], "file")

    def test_mcp_lists_tools_with_json_rpc(self):
        transport = FakeTransport(body={"jsonrpc": "2.0", "result": {"tools": []}})
        result = run_test("MCP server", {"url": "https://mcp.example.com"}, "tools", {},
                          transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual([call["body"]["method"] for call in transport.calls],
                         ["initialize", "notifications/initialized", "tools/list"])
        self.assertIn("text/event-stream", transport.calls[0]["headers"]["Accept"])

    def test_mcp_calls_a_tool_with_your_arguments(self):
        transport = FakeTransport(body={"jsonrpc": "2.0", "result": {"content": []}})
        result = run_test("MCP server", {"url": "https://mcp.example.com"}, "call",
                          {"tool": "get_values",
                           "arguments": '{"spreadsheet_id": "abc", "range": "Sheet1!A1"}'},
                          transport=transport)
        self.assertTrue(result["ok"], result)
        body = transport.calls[-1]["body"]
        self.assertEqual(body["method"], "tools/call")
        self.assertEqual(body["params"]["name"], "get_values")
        self.assertEqual(body["params"]["arguments"]["spreadsheet_id"], "abc")

    def test_mcp_rejects_bad_tool_arguments(self):
        transport = FakeTransport()
        result = run_test("MCP server", {"url": "https://mcp.example.com"}, "call",
                          {"tool": "get_values", "arguments": "[1, 2"}, transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("JSON", result["steps"][-1]["detail"])

    def test_mcp_oauth_without_a_token_asks_for_a_sign_in(self):
        result = run_test("MCP server", {"url": "https://mcp.example.com", "auth": "OAuth"},
                          "tools", {}, transport=FakeTransport())
        self.assertFalse(result["ok"])
        self.assertIn("Sign in with Google", result["steps"][-1]["detail"])

    def test_ai_provider_uses_the_right_model_path(self):
        transport = FakeTransport(body={"data": []})
        run_test("AI provider", {"url": "https://api.openai.com/v1", "model": "gpt-4o"},
                 "models", {}, transport=transport)
        self.assertEqual(transport.calls[0]["url"], "https://api.openai.com/v1/models")

        transport = FakeTransport(body={"models": []})
        run_test("AI provider", {"url": "http://localhost:11434", "model": "llama3",
                                 "api_format": "Ollama"}, "models", {}, transport=transport)
        self.assertEqual(transport.calls[0]["url"], "http://localhost:11434/api/tags")

    def test_a_full_model_address_is_not_doubled(self):
        transport = FakeTransport(body={"choices": []})
        run_test("AI provider", {"url": "https://integrate.api.nvidia.com/v1/chat/completions",
                                 "model": "thinkingmachines/inkling-2-mini",
                                 "api_key": "nvapi-secret"}, "generate", {}, transport=transport)
        self.assertEqual(transport.calls[0]["url"],
                         "https://integrate.api.nvidia.com/v1/chat/completions")
        self.assertEqual(transport.calls[0]["headers"]["Authorization"], "Bearer nvapi-secret")

    def test_own_request_fields_reach_the_test_request(self):
        transport = FakeTransport(body={"choices": []})
        run_test("AI provider", {"url": "https://integrate.api.nvidia.com/v1",
                                 "model": "m", "body": '{"reasoning_effort": "high"}'},
                 "generate", {}, transport=transport)
        self.assertEqual(transport.calls[0]["body"]["reasoning_effort"], "high")

    def test_the_nvidia_preset_uses_the_openai_style(self):
        preset = next(p for p in PRESETS if p["name"] == "NVIDIA NIM")
        self.assertEqual(preset["type"], "AI provider")
        self.assertEqual(preset["values"]["url"], "https://integrate.api.nvidia.com/v1")
        self.assertIn("reasoning_effort", preset["values"]["body"])

    def test_the_anthropic_key_uses_its_own_header(self):
        transport = FakeTransport(body={"content": []})
        run_test("AI provider", {"api_format": "Anthropic Messages", "url": "https://api.anthropic.com/v1",
                                 "model": "claude", "api_key": "sk-ant"}, "generate", {}, transport=transport)
        self.assertEqual(transport.calls[0]["headers"]["x-api-key"], "sk-ant")

    def test_oauth_sign_in_opens_the_authorization_page(self):
        transport = FakeTransport(status=302)
        config = {"auth_url": "https://appcenter.intuit.com/connect/oauth2",
                  "token_url": "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"}
        result = run_test("OAuth app", config, "sign_in", {}, transport=transport)
        self.assertTrue(result["ok"], result)
        self.assertEqual(transport.calls[0]["method"], "GET")
        self.assertEqual(transport.calls[0]["url"], config["auth_url"])

    def test_custom_request_rejects_bad_json(self):
        transport = FakeTransport()
        result = run_test("Custom", {"url": "https://api.example.com"}, "request",
                          {"path": "/items", "method": "POST", "body": "{bad"},
                          transport=transport)
        self.assertFalse(result["ok"])
        self.assertEqual(transport.calls, [])
        self.assertIn("JSON", result["steps"][-1]["detail"])

    def test_the_request_code_is_ready_to_run_with_requests(self):
        code = request_snippet("AI provider", {
            "url": "https://integrate.api.nvidia.com/v1", "model": "thinkingmachines/inkling-2-mini",
            "api_key": "nvapi-secret", "body": '{"temperature": 1}'}, "generate")
        self.assertTrue(code.startswith("import requests"))
        self.assertIn('"https://integrate.api.nvidia.com/v1/chat/completions"', code)
        self.assertIn("requests.post(", code)
        self.assertIn("Bearer PASTE_YOUR_KEY_HERE", code)
        self.assertIn('"temperature": 1', code)
        self.assertNotIn("nvapi-secret", code)
        compile(code, "snippet", "exec")

    def test_the_request_code_for_a_plain_get(self):
        code = request_snippet("REST API", {"url": "https://api.example.com/v1"}, "ping")
        self.assertIn('"https://api.example.com/v1"', code)
        self.assertIn("requests.get(url", code)
        compile(code, "snippet", "exec")

    def test_webhook_receiving_path_needs_no_call(self):
        result = run_test("Webhook", {"direction": "Incoming (trigger)", "path": "/hooks/orders"},
                          "receive", {}, transport=FakeTransport())
        self.assertTrue(result["ok"])
        self.assertIn("/hooks/orders", result["steps"][-1]["detail"])


if __name__ == "__main__":
    unittest.main()
