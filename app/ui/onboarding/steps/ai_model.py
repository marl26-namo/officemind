"""Step 4: default AI model provider."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QHBoxLayout

from app.services.ai import PROVIDERS
from app.ui.components import ChoiceCard
from app.ui.widgets import IconLabel, label

from .base import WizardStep, make_section

CARDS = (
    ("Groq", "bolt", "Fast hosted models. Needs an API key."),
    ("Google Gemini", "sparkles", "Google's multimodal models. Needs an API key."),
    ("Ollama (local)", "shield", "Private models on your own computer. No key needed."),
)


class AIModelStep(WizardStep):
    key = "ai"
    nav_title = "Pick your AI model"
    nav_hint = "Groq, Gemini or Ollama"
    title = "Choose your default AI model"
    subtitle = "This powers the assistant and your agents. You can switch whenever you like."

    def __init__(self):
        super().__init__()
        page, column = make_section(12)
        self.group = QButtonGroup(page)
        self.group.setExclusive(True)
        self.cards: dict[str, ChoiceCard] = {}
        for name, glyph, text in CARDS:
            card = ChoiceCard(glyph, name, text, PROVIDERS[name])
            self.group.addButton(card)
            self.cards[name] = card
            column.addWidget(card)
        self.cards["Groq"].setChecked(True)

        note = QHBoxLayout()
        note.setSpacing(8)
        note.addWidget(IconLabel("key", 15, "text3"))
        note.addWidget(label("Add or change API keys later in Settings, under AI Models.", "caption"), 1)
        column.addLayout(note)
        column.addStretch(1)
        self.add_section("AI model", page)

    def selected(self) -> tuple[str, str]:
        for name, card in self.cards.items():
            if card.isChecked():
                return name, PROVIDERS[name]
        return "Groq", PROVIDERS["Groq"]

    def collect(self) -> dict:
        name, key = self.selected()
        return {"ai_provider": key, "ai_provider_name": name}
