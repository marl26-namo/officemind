"""AI operations layer for OfficeMind.

OfficeMind does not own business records. It reads from the systems an organisation
already uses (IFMIS, Sage/Pastel, Excel, email, shared drives), prepares an exact
operation, opens the system's own sign-in or approval step through OfficeMindSign,
executes it through a declared connector and verifies the result. The modules here
are plain Python (no Qt):

* :mod:`.connectors` - connector capabilities, permissions, read/write limits, tests
* :mod:`.actions` - requests turned into proposals, then read / prepare / authorize /
  execute / verify
* :mod:`.sign` - the OfficeMindSign gateway to the native system's authorization; it
  never decides identity, roles or approvals, and keeps no authorization database
* :mod:`.runtime` - the AI plan, validated and passed to the action engine
* :mod:`.store` - operational records only (agents, connectors, policies, workflow
  state, proposals, results, audit evidence, sync metadata, short-lived drafts)
* :mod:`.policies` - the local boundary policy, the audit chain and the offline outbox
"""
from .actions import ActionEngine, ParseError, PROPOSAL_STATUSES, parse_request
from .connectors import (
    Capability, ConnectorError, ConnectorRegistry, ConnectorSpec, Limits, Permission,
    kinds, kind_for_type, spec_for_kind,
)
from .policies import AuditLog, OfflineQueue, PolicyDenied, PolicyEngine
from .runtime import OperationsRuntime, plan_request
from .sign import (
    ApprovalRejected, AuthorizationRejected, Interaction, LocalSignBridge,
    OfficeMindSignClient, SignatureRejected, SimulatedNativeSystem,
)
from .store import DraftStore, OpsStore

__all__ = [
    "ActionEngine", "ApprovalRejected", "AuditLog", "AuthorizationRejected", "Capability",
    "ConnectorError", "ConnectorRegistry", "ConnectorSpec", "DraftStore", "Interaction",
    "Limits", "LocalSignBridge", "OfficeMindSignClient", "OfflineQueue", "OperationsRuntime",
    "OpsStore", "PROPOSAL_STATUSES", "ParseError", "Permission", "PolicyDenied",
    "PolicyEngine", "SignatureRejected", "SimulatedNativeSystem", "kind_for_type", "kinds",
    "parse_request", "plan_request", "spec_for_kind",
]
