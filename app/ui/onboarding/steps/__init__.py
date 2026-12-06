"""Setup wizard steps, in display order."""
from __future__ import annotations

from .ai_model import AIModelStep
from .apps import AppsStep
from .base import WizardStep
from .details import DetailsStep
from .review import ReviewStep
from .workspace import WorkspaceStep


def build_steps(user_name: str = "") -> list[WizardStep]:
    return [WorkspaceStep(), DetailsStep(user_name), AppsStep(), AIModelStep(), ReviewStep()]


__all__ = [
    "AIModelStep", "AppsStep", "DetailsStep", "ReviewStep", "WizardStep",
    "WorkspaceStep", "build_steps",
]
