import json
import unittest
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

    def test_bad_response_is_reported(self):
        with self.assertRaises(AIError):
            self._call(record("a", "Groq", "OpenAI-compatible"), {"choices": []})


if __name__ == "__main__":
    unittest.main()
