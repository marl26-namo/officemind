import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from app.services import ai
from app.services.ai import AIError, generate_reply, provider_choices, register_providers


def record(pid, name, style, **config):
    return {"id": pid, "name": name, "type": "AI provider",
            "config": {"api_format": style, "url": "https://api.example.com/v1",
                       "model": "m1", "api_key": "k", **config}}


class Resp:
    def __init__(self, data): self.data = data
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return json.dumps(self.data).encode()


class CustomProviderTests(unittest.TestCase):
    def tearDown(self):
        register_providers([])

    def test_fresh_project_has_no_providers(self):
        register_providers([])
        self.assertEqual(provider_choices(), [])
        with self.assertRaises(AIError):
            generate_reply("", "hi")

    def test_only_ai_provider_records_are_registered(self):
        register_providers([record("a", "Groq", "OpenAI-compatible"),
                            {"id": "b", "name": "Other", "type": "REST API", "config": {}}])
        self.assertEqual(provider_choices(), [("Groq", "a")])

    def _call(self, rec, reply):
        register_providers([rec])
        seen = {}

        def fake(request, timeout=0):
            seen["url"], seen["headers"] = request.full_url, dict(request.header_items())
            seen["body"] = json.loads(request.data)
            return Resp(reply)
        with patch.object(ai, "urlopen", fake):
            return generate_reply(rec["id"], "hello"), seen

    def test_openai_compatible(self):
        text, seen = self._call(record("a", "Groq", "OpenAI-compatible"),
                                {"choices": [{"message": {"content": " hi "}}]})
        self.assertEqual(text, "hi")
        self.assertTrue(seen["url"].endswith("/v1/chat/completions"))
        self.assertEqual(seen["headers"]["Authorization"], "Bearer k")

    def test_anthropic_messages(self):
        text, seen = self._call(record("c", "Claude", "Anthropic Messages", system_prompt="Be brief"),
                                {"content": [{"type": "text", "text": "yo"}]})
        self.assertEqual(text, "yo")
        self.assertTrue(seen["url"].endswith("/v1/messages"))
        self.assertEqual(seen["body"]["system"], "Be brief")
        self.assertIn("X-api-key", seen["headers"])

    def test_gemini_and_ollama(self):
        text, seen = self._call(record("g", "Gemini", "Google Gemini"),
                                {"candidates": [{"content": {"parts": [{"text": "g"}]}}]})
        self.assertEqual((text, seen["url"].endswith("models/m1:generateContent")), ("g", True))
        text, seen = self._call(record("o", "Local", "Ollama", api_key=""),
                                {"message": {"content": "o"}})
        self.assertEqual((text, seen["url"].endswith("/api/chat")), ("o", True))

    def test_requests_name_the_app(self):
        _text, seen = self._call(record("a", "Groq", "OpenAI-compatible"),
                                  {"choices": [{"message": {"content": "ok"}}]})
        headers = {k.lower(): v for k, v in seen["headers"].items()}
        self.assertEqual(headers.get("user-agent"), "OfficeMind")

    def test_a_firewall_block_is_explained(self):
        register_providers([record("a", "Groq", "OpenAI-compatible")])

        def blocked(request, timeout=0):
            raise urllib.error.HTTPError("https://api.example.com", 403, "Forbidden", {},
                                         io.BytesIO(b'{"error":{"code":1010}}'))
        with patch.object(ai, "urlopen", blocked):
            with self.assertRaises(AIError) as caught:
                generate_reply("a", "hello")
        self.assertIn("1010", str(caught.exception))
        self.assertIn("firewall", str(caught.exception))

    def test_a_full_request_address_is_not_doubled(self):
        rec = record("n", "NVIDIA", "OpenAI-compatible",
                     url="https://integrate.api.nvidia.com/v1/chat/completions",
                     model="thinkingmachines/inkling-2-mini")
        text, seen = self._call(rec, {"choices": [{"message": {"content": "12"}}]})
        self.assertEqual(text, "12")
        self.assertEqual(seen["url"], "https://integrate.api.nvidia.com/v1/chat/completions")

    def test_own_request_fields_go_into_the_body(self):
        rec = record("n", "NVIDIA", "OpenAI-compatible",
                     body='{"temperature": 1, "top_p": 1, "reasoning_effort": "high",'
                          ' "stream": true}')
        _text, seen = self._call(rec, {"choices": [{"message": {"content": "ok"}}]})
        self.assertEqual(seen["body"]["temperature"], 1)
        self.assertEqual(seen["body"]["top_p"], 1)
        self.assertEqual(seen["body"]["reasoning_effort"], "high")
        # One answer is read as JSON, so a stream request is sent as one answer.
        self.assertIs(seen["body"]["stream"], False)
        self.assertEqual(seen["body"]["model"], "m1")

    def test_bad_response_is_reported(self):
        with self.assertRaises(AIError):
            self._call(record("a", "Groq", "OpenAI-compatible"), {"choices": []})


if __name__ == "__main__":
    unittest.main()
