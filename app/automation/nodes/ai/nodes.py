"""AI nodes: text generation, extraction, classification and summarization.

They use the AI provider integrations a person added under Integrations, through
``app.services.ai``. A test run never calls the provider. Plain Python, no Qt.
"""
from __future__ import annotations

from ..base import NodeResult
from ..common import NodeInputError, SpecNode, json_answer, render_value, text_of, value_from


class _AINode(SpecNode):
    """Shared work: find the provider and send one question."""

    def _provider(self, config: dict) -> str:
        from ....services import ai

        return str(config.get("provider_id") or "").strip() or ai.default_provider_id()

    def _ask(self, config: dict, runtime, prompt: str, system: str = "") -> str:
        if getattr(runtime, "dry_run", True):
            raise _TestRun()
        from ....services import ai

        provider = self._provider(config)
        if not provider:
            raise NodeInputError("No AI provider is set up. Add one under Integrations → "
                                 "Add → AI provider, then choose it in this step.")
        return ai.generate_reply(provider, prompt, system)


class _TestRun(Exception):
    """Raised inside a test run so no AI request is sent."""


class AIGenerateNode(_AINode):
    type = "ai_generate"
    profile = "ai_generate"
    category = "ai"

    def execute(self, node, config, context, runtime):
        prompt = render_value(config.get("prompt") or "", context).strip()
        if not prompt:
            raise NodeInputError("Write the prompt for the AI.")
        system = render_value(config.get("system") or "", context).strip()
        try:
            answer = self._ask(config, runtime, prompt, system)
        except _TestRun:
            return NodeResult("skipped", note="Test run: the AI is not called.")
        return NodeResult(output={config.get("save_as") or "answer": answer},
                          note=f"The AI wrote {len(answer)} character(s).")


class AIExtractNode(_AINode):
    type = "ai_extract"
    profile = "ai_extract"
    category = "ai"

    def validate(self, config, node=None):
        return [] if str(config.get("fields") or "").strip() else \
            ["Name the fields the AI must find."]

    def execute(self, node, config, context, runtime):
        text = render_value(config.get("text") or "", context).strip()
        names = [n.strip() for n in str(config.get("fields") or "").split(",") if n.strip()]
        if not text:
            raise NodeInputError("Choose the text the AI reads.")
        if not names:
            raise NodeInputError("Name the fields the AI must find.")
        prompt = (f"Read this text and answer with one JSON object only. "
                  f"Use exactly these keys: {', '.join(names)}. "
                  f"Use null for a value that is not there.\n\nText:\n{text}")
        try:
            answer = self._ask(config, runtime, prompt, "You extract data. Answer with JSON only.")
        except _TestRun:
            return NodeResult("skipped", note="Test run: the AI is not called.")
        try:
            values = json_answer(answer)
        except ValueError as exc:
            raise NodeInputError(str(exc)) from None
        if not isinstance(values, dict):
            raise NodeInputError("The AI did not answer with a JSON object.")
        missing = [n for n in names if n not in values]
        note = f"Read {len(names) - len(missing)} of {len(names)} field(s)."
        if missing:
            note += " Missing: " + ", ".join(missing) + "."
        return NodeResult(output={config.get("save_as") or "extracted": values}, note=note)


class AIClassifyNode(_AINode):
    type = "ai_classify"
    profile = "ai_classify"
    category = "ai"

    def validate(self, config, node=None):
        return [] if str(config.get("categories") or "").strip() else \
            ["Name at least one category."]

    def execute(self, node, config, context, runtime):
        text = render_value(config.get("text") or "", context).strip()
        categories = [c.strip() for c in str(config.get("categories") or "").split(",") if c.strip()]
        if not text:
            raise NodeInputError("Choose the text the AI must classify.")
        if not categories:
            raise NodeInputError("Name the categories, separated by commas.")
        prompt = (f"Choose exactly one category from this list: {', '.join(categories)}.\n"
                  f"Answer with the category only, without any other word.\n\nText:\n{text}")
        try:
            answer = self._ask(config, runtime, prompt, "You sort text into one category.")
        except _TestRun:
            return NodeResult("skipped", note="Test run: the AI is not called.")
        match = next((c for c in categories if c.lower() == answer.strip().strip(".").lower()), "")
        if not match:
            match = next((c for c in categories if c.lower() in answer.lower()), "")
        if not match:
            raise NodeInputError(f"The AI answered '{answer[:80]}', which is not one of your "
                                 f"categories. Try again or make the categories clearer.")
        return NodeResult(output={config.get("save_as") or "classification": match},
                          note=f"Category: {match}.")


class AISummarizeNode(_AINode):
    type = "ai_summarize"
    profile = "ai_summarize"
    category = "ai"

    def execute(self, node, config, context, runtime):
        text = text_of(value_from(config, context, "text", "")).strip()
        if not text:
            raise NodeInputError("Choose the text the AI must summarize.")
        length = {"short": "one or two sentences", "medium": "one short paragraph",
                  "detailed": "a few short paragraphs"}.get(
                      str(config.get("length") or "medium"), "one short paragraph")
        prompt = (f"Summarize the text below in {length}. Write plain text only.\n\n"
                  f"Text:\n{text[:20000]}")
        try:
            answer = self._ask(config, runtime, prompt, "You write short, clear summaries.")
        except _TestRun:
            return NodeResult("skipped", note="Test run: the AI is not called.")
        return NodeResult(output={config.get("save_as") or "summary": answer},
                          note=f"Summary: {len(answer)} character(s).")


__all__ = ["AIClassifyNode", "AIExtractNode", "AIGenerateNode", "AISummarizeNode"]
