"""Input validation shared by the auth and onboarding forms."""
from __future__ import annotations

import re

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def is_valid_email(value: str) -> bool:
    return _EMAIL.fullmatch(value.strip()) is not None


def password_score(password: str) -> int:
    """Rough 0-4 strength score: length, long length, mixed case, digit or symbol."""
    if not password:
        return 0
    points = (
        len(password) >= 8,
        len(password) >= 12,
        bool(re.search(r"[a-z]", password) and re.search(r"[A-Z]", password)),
        bool(re.search(r"[\d\W_]", password)),
    )
    return max(1, sum(points))
