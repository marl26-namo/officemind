"""Staff AI agents: org directory, per-agent workflows, approvals and channels.

Everything in this package is plain Python (no Qt) so it can run headless on
the central workstation and be tested without a display.
"""
from .store import OrgStore, ValidationError  # noqa: F401
