"""Small synchronous clients for hosted and local chat-completion APIs."""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any

from PySide6.QtCore import QSettings

from .credentials import get_provider_key


class AIError(Exception):
    """An actionable provider or configuration error."""


PROVIDERS = {
    "Groq": "groq",
    "Google Gemini": "gemini",
    "Ollama (local)": "ollama",
}


def _provider_setting(variable: str, default: str) -> str:
    value = os.environ.get(variable)
    if value:
        return value
    configured = QSettings("OfficeMind", "OfficeMindAI").value(
        f"providers/config/{variable}", default)
    return configured if isinstance(configured, str) and configured.strip() else default


def generate_reply(provider: str, prompt: str) -> str:
    """Generate a reply; provider credentials are read from the OS vault or env."""
    try:
        if provider == "groq":
            key = get_provider_key("GROQ_API_KEY")
            if not key:
                raise AIError("Add a Groq API key in Settings → AI Models or set GROQ_API_KEY.")
            data = _post_json(
                "https://api.groq.com/openai/v1/chat/completions",
                {"Authorization": f"Bearer {key}"},
                {
                    "model": _provider_setting("GROQ_MODEL", "llama-3.3-70b-versatile"),
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            return _required_text(data, ("choices", 0, "message", "content"))
        if provider == "gemini":
            key = get_provider_key("GEMINI_API_KEY")
            if not key:
                raise AIError("Add a Gemini API key in Settings → AI Models or set GEMINI_API_KEY.")
            model = _provider_setting("GEMINI_MODEL", "gemini-2.5-flash")
            data = _post_json(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                {"x-goog-api-key": key},
                {"contents": [{"parts": [{"text": prompt}]}]},
            )
            return _required_text(data, ("candidates", 0, "content", "parts", 0, "text"))
        if provider == "ollama":
            endpoint = _provider_setting(
                "OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
            model = _provider_setting("OLLAMA_MODEL", "llama3.2")
            data = _post_json(
                f"{endpoint}/api/chat",
                {},
                {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False},
            )
            return _required_text(data, ("message", "content"))
        raise AIError(f"Unknown AI provider: {provider}.")
    except AIError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        if isinstance(exc, HTTPError):
            detail = exc.read(1000).decode("utf-8", errors="replace")
            raise AIError(f"AI provider returned HTTP {exc.code}: {detail or exc.reason}") from exc
        raise AIError(f"AI request failed: {exc}") from exc


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urlopen(request, timeout=90) as response:
        parsed = json.loads(response.read(5 * 1024 * 1024).decode("utf-8"))
    if not isinstance(parsed, dict):
        raise AIError("AI provider returned an unexpected response.")
    return parsed


def _required_text(data: Any, path: tuple[Any, ...]) -> str:
    value = data
    try:
        for part in path:
            value = value[part]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError("AI provider response did not contain generated text.") from exc
    if not isinstance(value, str) or not value.strip():
        raise AIError("AI provider returned an empty response.")
    return value.strip()
