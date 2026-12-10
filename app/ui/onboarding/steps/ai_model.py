"""Step 4: AI models are custom integrations, so nothing is chosen here."""
from __future__ import annotations

from app.ui.widgets import label

from .base import WizardStep, make_section


class AIModelStep(WizardStep):
    key = "ai"
    nav_title = "AI models"
    nav_hint = "Claude, ChatGPT, Groq, any"
    title = "Add your AI models later"
    subtitle = ("No AI provider is built in. Add Claude, ChatGPT / OpenAI, Groq, Gemini, Ollama "
                "or any compatible service from Integrations, then link it to your agents.")

    def __init__(self):
        super().__init__()
        page, column = make_section(12)
        column.addWidget(label(
            "Integrations → Add custom integration → AI provider. You enter the base URL, model "
            "name and API key; agents and the assistant can then use it.", "caption", True))
        column.addStretch(1)
        self.add_section("AI model", page)

    def selected(self) -> tuple[str, str]:
        return "", ""

    def collect(self) -> dict:
        return {"ai_provider": "", "ai_provider_name": ""}
