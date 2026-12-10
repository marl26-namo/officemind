"""Small synchronous clients for any chat-completion API.

Nothing is built in: every AI provider (Claude, ChatGPT / OpenAI, Groq, Gemini, Ollama,
OpenRouter, a self-hosted server ...) is a custom ``AI provider`` integration that the
person adds under Integrations. Four request styles cover almost every service:

* ``OpenAI-compatible``  - OpenAI, Groq, OpenRouter, Mistral, DeepSeek, Together, vLLM, LM Studio ...
* ``Anthropic Messages`` - Claude
* ``Google Gemini``      - Gemini
* ``Ollama``             - local Ollama server
"""
from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class AIError(Exception):
    """An actionable provider or configuration error."""


AI_TYPE = "AI provider"
_PROVIDERS: dict[str, dict] = {}


def register_providers(records) -> None:
    """Called whenever integrations change; keeps only the AI provider records."""
    _PROVIDERS.clear()
    for record in records or []:
        if isinstance(record, dict) and record.get("type") == AI_TYPE and record.get("id"):
            _PROVIDERS[record["id"]] = record


def provider_choices() -> list[tuple[str, str]]:
    """[(display name, provider id)] for pickers. Empty on a fresh project."""
    return [(r["name"], pid) for pid, r in _PROVIDERS.items()]


def get_provider(provider_id: str) -> dict | None:
    return _PROVIDERS.get(provider_id)


def default_provider_id() -> str:
    return next(iter(_PROVIDERS), "")


def _join(base: str, path: str) -> str:
    base = base.rstrip("/")
    return base if base.endswith(path) else base + path


def _extra_headers(config: dict) -> dict[str, str]:
    for key in ("headers",):
        raw = (config.get(key) or "").strip()
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
    return {}


def _max_tokens(config: dict, default: int = 1024) -> int:
    try:
        return max(1, int(str(config.get("max_tokens") or default)))
    except ValueError:
        return default


def generate_reply(provider_id: str, prompt: str, system: str = "") -> str:
    """Send ``prompt`` to the AI provider integration ``provider_id`` and return its text."""
    record = get_provider(provider_id)
    if record is None:
        raise AIError("No AI provider is set up. Add one under Integrations → Add → AI provider.")
    config = record.get("config", {})
    system = (system or config.get("system_prompt") or "").strip()
    style = config.get("api_format", "OpenAI-compatible")
    base, model = (config.get("url") or "").strip(), (config.get("model") or "").strip()
    key = (config.get("api_key") or "").strip()
    headers = _extra_headers(config)
    if not base or not model:
        raise AIError(f"{record['name']} needs a base URL and a model name.")
    try:
        if style == "Anthropic Messages":
            body: dict[str, Any] = {"model": model, "max_tokens": _max_tokens(config),
                                    "messages": [{"role": "user", "content": prompt}]}
            if system:
                body["system"] = system
            data = _post_json(_join(base, "/v1/messages") if not base.rstrip("/").endswith("/v1")
                              else _join(base, "/messages"),
                              {"x-api-key": key, "anthropic-version": config.get("api_version") or "2023-06-01",
                               **headers}, body)
            parts = data.get("content")
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)) \
                if isinstance(parts, list) else ""
            return _clean(text)
        if style == "Google Gemini":
            body = {"contents": [{"parts": [{"text": prompt}]}]}
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            url = base if ":generateContent" in base else \
                f"{base.rstrip('/')}/models/{model}:generateContent"
            data = _post_json(url, {"x-goog-api-key": key, **headers}, body)
            return _required_text(data, ("candidates", 0, "content", "parts", 0, "text"))
        if style == "Ollama":
            msgs = ([{"role": "system", "content": system}] if system else []) + \
                [{"role": "user", "content": prompt}]
            data = _post_json(_join(base, "/api/chat"), headers,
                              {"model": model, "messages": msgs, "stream": False})
            return _required_text(data, ("message", "content"))
        msgs = ([{"role": "system", "content": system}] if system else []) + \
            [{"role": "user", "content": prompt}]
        auth = {"Authorization": f"Bearer {key}"} if key else {}
        data = _post_json(_join(base, "/chat/completions"), {**auth, **headers},
                          {"model": model, "messages": msgs})
        return _required_text(data, ("choices", 0, "message", "content"))
    except AIError:
        raise
    except HTTPError as exc:
        detail = exc.read(1000).decode("utf-8", errors="replace")
        raise AIError(f"{record['name']} returned HTTP {exc.code}: {detail or exc.reason}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise AIError(f"{record['name']} request failed: {exc}") from exc


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    headers = {k: v for k, v in headers.items() if v not in ("", None)}
    request = Request(url, data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json", **headers}, method="POST")
    with urlopen(request, timeout=90) as response:
        parsed = json.loads(response.read(5 * 1024 * 1024).decode("utf-8"))
    if not isinstance(parsed, dict):
        raise AIError("AI provider returned an unexpected response.")
    return parsed


def _clean(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AIError("AI provider returned an empty response.")
    return value.strip()


def _required_text(data: Any, path: tuple[Any, ...]) -> str:
    value = data
    try:
        for part in path:
            value = value[part]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError("AI provider response did not contain generated text.") from exc
    return _clean(value)
