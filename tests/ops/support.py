"""Shared fakes for the operations-layer tests. Nothing here is a live service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.ops import (
    ActionEngine, AuditLog, ConnectorRegistry, DraftStore, OfflineQueue, OpsStore,
    PolicyEngine, SimulatedNativeSystem,
)


class Response:
    def __init__(self, status: int = 200, body=None):
        self.status, self.body = status, body


class Clock:
    def __init__(self):
        self.value = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.value

    def advance(self, **kwargs):
        self.value = self.value + timedelta(**kwargs)


class Transport:
    """A fake connector transport. It answers locally; it contacts no system."""

    def __init__(self, responses=None):
        self.calls: list[dict] = []
        self.responses = list(responses or [])
        self.fail = False

    def __call__(self, call: dict):
        self.calls.append(call)
        if self.fail:
            raise ConnectionError("system unreachable")
        if self.responses:
            return self.responses.pop(0)
        return Response(200, {"ok": True})


def build(transport=None):
    clock = Clock()
    store = OpsStore(None)
    transport = transport or Transport()
    registry = ConnectorRegistry(store, clock=clock)
    audit = AuditLog(store, clock=clock)
    outbox = OfflineQueue(store, clock=clock)
    policies = PolicyEngine(store, clock=clock)
    drafts = DraftStore(store, clock=clock)
    sign = SimulatedNativeSystem(clock=clock)
    engine = ActionEngine(store, registry, sign, policies=policies, audit=audit,
                          outbox=outbox, drafts=drafts, transport=transport, clock=clock)
    connector = registry.add("Sage", "HTTP API", {"url": "https://sage.example/api"},
                             granted=["api:read", "api:write"])
    return {"clock": clock, "store": store, "transport": transport, "registry": registry,
            "audit": audit, "outbox": outbox, "policies": policies, "drafts": drafts,
            "sign": sign, "engine": engine, "connector": connector}


def native_reference(support, proposal, decided_by="Maya Phiri", approve=True):
    """Get the native system's answer for a prepared proposal."""
    request_id = proposal.get("native_request_id", "")
    if not request_id:
        started = support["sign"].begin(
            connector_id=proposal["connector_id"], system=proposal["target_system"],
            operation=proposal["operation"], payload_hash=proposal["payload_hash"],
            employee_id=proposal["requested_by"])
        request_id = started["request_id"]
    return support["sign"].decide(request_id, approve=approve,
                                  decided_by=decided_by)["reference"]


# Name kept for callers written against the earlier fixture.
approve = native_reference
