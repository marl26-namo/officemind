import json
import unittest
from unittest.mock import patch

from app.services.ai import AIError, _provider_setting, generate_reply


class FakeResponse:
    def __init__(self, value):
        self.body = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, _limit):
        return self.body


class AIProviderTests(unittest.TestCase):
    def _assert_provider(self, provider, response, expected, key=None):
        with patch("app.services.ai.get_provider_key", return_value=key), patch(
                "app.services.ai.urlopen", return_value=FakeResponse(response)) as open_url:
            self.assertEqual(generate_reply(provider, "hello"), expected)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertIn(b"hello", request.data)

    def test_groq_response(self):
        self._assert_provider(
            "groq",
            {"choices": [{"message": {"content": "Groq says hi"}}]},
            "Groq says hi",
            "test-key",
        )

    def test_gemini_response(self):
        self._assert_provider(
            "gemini",
            {"candidates": [{"content": {"parts": [{"text": "Gemini says hi"}]}}]},
            "Gemini says hi",
            "test-key",
        )

    def test_ollama_response(self):
        self._assert_provider(
            "ollama",
            {"message": {"content": "Local model says hi"}},
            "Local model says hi",
        )

    def test_hosted_provider_requires_a_key(self):
        with patch("app.services.ai.get_provider_key", return_value=None), patch(
                "app.services.ai.urlopen") as open_url:
            with self.assertRaisesRegex(AIError, "GROQ_API_KEY"):
                generate_reply("groq", "hello")
        open_url.assert_not_called()

    def test_imported_provider_settings_are_used_but_environment_wins(self):
        with patch.dict("os.environ", {"GROQ_MODEL": ""}), patch(
                "app.services.ai.QSettings") as settings_type:
            settings_type.return_value.value.return_value = "imported-model"
            self.assertEqual(_provider_setting("GROQ_MODEL", "default-model"), "imported-model")
        with patch.dict("os.environ", {"GROQ_MODEL": "environment-model"}):
            self.assertEqual(
                _provider_setting("GROQ_MODEL", "default-model"), "environment-model")


if __name__ == "__main__":
    unittest.main()
