"""Integration framework (Phase 3).

The same five pieces serve every app:

    integration registry   -> which apps exist and what they can do
    connection manager     -> the saved sign-in details for one run
    integration executor   -> checks, sign-in, timeout, retries and errors
    provider modules       -> one small class per app
    workflow node          -> turns any action into a normal workflow step

Adding an app means one provider module; the engine and the node do not change.

Plain Python, no Qt.
"""
from __future__ import annotations

from .base import (ActionError, ActionSpec, AuthError, CredentialError, InputField,
                   Integration, IntegrationError, IntegrationResult, IntegrationTimeout,
                   ServiceError)
from .connections import ConnectionManager
from .executor import IntegrationExecutor
from .http import HttpClient, HttpResponse
from .registry import IntegrationRegistry, default_registry

__all__ = ["ActionError", "ActionSpec", "AuthError", "ConnectionManager", "CredentialError",
           "HttpClient", "HttpResponse", "InputField", "Integration", "IntegrationError",
           "IntegrationExecutor", "IntegrationRegistry", "IntegrationResult",
           "IntegrationTimeout", "ServiceError", "default_registry"]
