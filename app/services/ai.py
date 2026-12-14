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
# Some services (Groq for one) sit behind a firewall that refuses requests without a
# browser-like name and answer "HTTP 403: error code 1010". The app names itself.
_HEADERS = {"User-Agent": "OfficeMind", "Accept": "application/json"}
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
    base = (base or "").strip().rstrip("/")
    if not path or base.endswith(path.rstrip("/")):
        return base
    return base + path


# The end of an address that is already one request. People often paste the whole
# address they were given (https://host/v1/chat/completions) into "Base URL".
_REQUEST_ENDS = ("/chat/completions", "/completions", "/messages", "/api/chat",
                 "/api/generate", "/api/tags", "/models")


def _api_base(base: str) -> str:
    """The base address, even when a full request address was pasted."""
    text = (base or "").strip().rstrip("/")
    for ending in _REQUEST_ENDS:
        if text.endswith(ending):
            return text[: -len(ending)]
    return text


def chat_endpoint(base: str, style: str = "OpenAI-compatible", model: str = "") -> str:
    """The full address of one chat request, from a base URL or a full request URL."""
    text = (base or "").strip().rstrip("/")
    if style == "Google Gemini":
        if ":generateContent" in text:
            return text
        return f"{_api_base(text)}/models/{model}:generateContent"
    if style == "Anthropic Messages":
        root = _api_base(text)
        return _join(root, "/messages") if root.endswith("/v1") else _join(root, "/v1/messages")
    if style == "Ollama":
        return _join(_api_base(text), "/api/chat")
    return _join(_api_base(text), "/chat/completions")


def models_endpoint(base: str, style: str = "OpenAI-compatible") -> str:
    """The full address that lists the models of this provider."""
    root = _api_base(base)
    return _join(root, "/api/tags") if style == "Ollama" else _join(root, "/models")


def extra_body(config: dict) -> dict:
    """Request fields typed as JSON, such as temperature, top_p or reasoning_effort.

    A service that wants its own field works here without a new request style.
    """
    raw = str(config.get("body") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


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
    # Fields the person typed as JSON (temperature, reasoning_effort ...). Streams
    # cannot be read here, so a stream request is always sent as one answer.
    extra = extra_body(config)
    try:
        if style == "Anthropic Messages":
            body: dict[str, Any] = {**extra, "model": model, "max_tokens": _max_tokens(config),
                                    "messages": [{"role": "user", "content": prompt}]}
            if system:
                body["system"] = system
            body["stream"] = False
            data = _post_json(chat_endpoint(base, style, model),
                              {"x-api-key": key, "anthropic-version": config.get("api_version") or "2023-06-01",
                               **headers}, body)
            parts = data.get("content")
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)) \
                if isinstance(parts, list) else ""
            return _clean(text)
        if style == "Google Gemini":
            body = {**extra, "contents": [{"parts": [{"text": prompt}]}]}
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            data = _post_json(chat_endpoint(base, style, model),
                              {"x-goog-api-key": key, **headers}, body)
            return _required_text(data, ("candidates", 0, "content", "parts", 0, "text"))
        if style == "Ollama":
            msgs = ([{"role": "system", "content": system}] if system else []) + \
                [{"role": "user", "content": prompt}]
            data = _post_json(chat_endpoint(base, style, model), headers,
                              {**extra, "model": model, "messages": msgs, "stream": False})
            return _required_text(data, ("message", "content"))
        msgs = ([{"role": "system", "content": system}] if system else []) + \
            [{"role": "user", "content": prompt}]
        auth = {"Authorization": f"Bearer {key}"} if key else {}
        body = {**extra, "model": model, "messages": msgs, "stream": False}
        if str(config.get("max_tokens") or "").strip():
            body["max_tokens"] = _max_tokens(config)
        url = chat_endpoint(base, style, model)
        # Some models (Groq serves several of them) now and then answer with a function call
        # instead of text. The service refuses that with HTTP 400 "tool_use_failed". The app
        # never asks for a tool, so the same question is sent once more with a clear note.
        for attempt in range(2):
            try:
                data = _post_json(url, {**auth, **headers}, body)
                return _required_text(data, ("choices", 0, "message", "content"))
            except HTTPError as exc:
                detail = _error_body(exc)
                if _tool_call_failed(detail):
                    if not attempt:
                        body = {**body, "messages": msgs[:-1] + [
                            {"role": "user", "content": prompt + NO_TOOL_NOTE}]}
                        continue
                    raise AIError(_tool_text(record)) from exc
                raise AIError(_http_text(record, exc.code, detail or str(exc.reason))) from exc
        raise AIError("The AI did not finish the answer. Try again.")
    except AIError:
        raise
    except HTTPError as exc:
        detail = exc.read(1000).decode("utf-8", errors="replace")
        if _tool_call_failed(detail):
            raise AIError(_tool_text(record)) from exc
        raise AIError(_http_text(record, exc.code, detail or str(exc.reason))) from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise AIError(f"{record['name']} request failed: {exc}") from exc


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    headers = {k: v for k, v in headers.items() if v not in ("", None)}
    request = Request(url, data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json", **_HEADERS, **headers},
                      method="POST")
    with urlopen(request, timeout=90) as response:
        parsed = json.loads(response.read(5 * 1024 * 1024).decode("utf-8"))
    if not isinstance(parsed, dict):
        raise AIError("AI provider returned an unexpected response.")
    return parsed


# Added to the question when a model answers with a function call, which the app never asks for.
NO_TOOL_NOTE = ("\n\nDo not call any tool and do not write a function call. Answer with plain "
                "JSON text only, using the keys the system prompt asks for.")


def _error_body(exc: HTTPError) -> str:
    """The text of a failed answer, without using it up (it is read again later)."""
    try:
        return exc.read(1000).decode("utf-8", errors="replace")
    except Exception:                                   # noqa: BLE001 - only for the check
        return ""


def _tool_call_failed(detail: str) -> bool:
    """True for a service message that says the model tried to use a tool."""
    text = str(detail or "")
    return "tool_use_failed" in text or "Tool choice is none" in text


def _tool_text(record: dict) -> str:
    return (f"{record['name']} stopped the answer because the model tried to use a tool "
            f"instead of writing text. Send the message again. If the problem stays, "
            f"choose another model in the provider settings.")


def _http_text(record: dict, code: int, detail: str) -> str:
    """A short, safe message for a failed request."""
    if "1010" in detail:
        return (f"{record['name']} refused the request (HTTP {code}, error code 1010). "
                "The service firewall blocked it. Check the base URL in the provider "
                "settings, or ask the service to allow the app.")
    return f"{record['name']} returned HTTP {code}: {detail or 'no detail'}"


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
