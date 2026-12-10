"""Connect the operations layer to one workspace.

This is the only place where the Qt-free operations layer is assembled for the
application. It builds the store, connector registry, policy boundary, audit log,
offline queue, OfficeMindSign gateway and the action engine, and it connects the
AI planner of :mod:`app.ops.runtime`.

Two modes exist and are never mixed:

``simulation``  no live system is contacted. A local simulated transport answers
                calls and :class:`SimulatedNativeSystem` stands in for the target
                system's own sign-in. Every result is marked simulated and is
                **not** production-ready.
``live``        a configured OfficeMindSign gateway address and real connector
                transports are used. Nothing in this module fabricates a result.

Plain Python, no Qt, so the whole flow can be tested headless.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..ops import (
    ActionEngine, AuditLog, ConnectorError, ConnectorRegistry, DraftStore, Limits,
    OfficeMindSignClient, OfflineQueue, OpsStore, OperationsRuntime, PolicyEngine,
    SimulatedNativeSystem, kind_for_type, spec_for_kind,
)
from ..ops.base import NotConfigured
from ..ops.connectors import config_from_integration, validate_connector
from ..ops.store import new_id
from .connections import ConnectionStore
from .integrations import WorkspaceJson

SIMULATION_NOTE = (
    "Simulation mode: OfficeMind contacts no live system. Results, health checks "
    "and native approvals here are test data, not production evidence."
)
LIVE_NOTE = "Live mode: calls use the saved connections and the OfficeMindSign gateway."

CONFIG_RELATIVE = "settings/operations.json"


class Response:
    """A small transport answer with the fields the operations layer reads."""

    def __init__(self, status: int = 200, body=None):
        self.status, self.body = status, body


class SimulatedTransport:
    """Answers connector calls locally. Never contacts a system. Tests and previews."""

    production_ready = False

    def __init__(self, responses=None):
        self.calls: list[dict] = []
        self.responses = list(responses or [])
        self.fail = False

    def __call__(self, call: dict):
        self.calls.append(call)
        if self.fail:
            raise ConnectionError("simulated system unreachable")
        if self.responses:
            return self.responses.pop(0)
        payload = call.get("payload") or {}
        body = {
            "ok": True, "simulated": True, "operation": call.get("operation", ""),
            "system": (call.get("connector") or {}).get("name", ""),
            "record": payload.get("record", ""),
            "items": payload.get("items", []),
            "answer": "simulated result",
        }
        return Response(200, body)


def _headers_from_connection(values: dict) -> dict[str, str]:
    """Auth headers from a saved connection. Secrets never reach the operations store."""
    auth = str(values.get("auth") or "None")
    headers: dict[str, str] = {}
    if auth == "Bearer token" and values.get("token"):
        headers["Authorization"] = f"Bearer {values['token']}"
    elif auth == "API key" and values.get("api_key"):
        headers[str(values.get("header_name") or "X-API-Key")] = str(values["api_key"])
    elif auth == "Basic" and values.get("username"):
        raw = f"{values.get('username', '')}:{values.get('password', '')}".encode("utf-8")
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
    return headers


class HttpTransport:
    """Real HTTP calls for HTTP API and MCP connectors.

    Routing settings come from the connector record; credentials come from the saved
    connection the connector points at. OfficeMind never copies either into a proposal.
    """

    production_ready = True

    def __init__(self, workspace, lookup, timeout: int = 20):
        self.connections = ConnectionStore(workspace)
        self.lookup, self.timeout = lookup, timeout

    def __call__(self, call: dict):
        connector_id = (call.get("connector") or {}).get("id", "")
        record = self.lookup(connector_id) or {}
        config = record.get("config") or {}
        url = str(config.get("url") or "").strip()
        if not url:
            raise NotConfigured("This connector has no address. Add its URL.")
        values = self.connections.values(record.get("connection_id", "")) if record.get("connection_id") else {}
        body = {"operation": call.get("operation", ""), "payload": call.get("payload") or {}}
        request = Request(
            url, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "OfficeMind",
                     **_headers_from_connection(values)})
        try:
            with urlopen(request, timeout=self.timeout) as answer:  # noqa: S310 - https only
                raw = answer.read(2 * 1024 * 1024)
                try:
                    parsed = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    parsed = {"raw": raw.decode("utf-8", errors="replace")[:2000]}
                return Response(answer.status, parsed)
        except HTTPError as exc:
            detail = exc.read(2000).decode("utf-8", errors="replace")
            return Response(exc.code, {"error": detail or str(exc.reason)})
        except (URLError, OSError) as exc:
            raise ConnectionError(f"The system was not reached: {exc}") from exc


def read_config(workspace) -> dict:
    if workspace is None:
        return {}
    try:
        data = WorkspaceJson(workspace, CONFIG_RELATIVE).read({})
    except Exception:                                   # noqa: BLE001 - config is optional
        return {}
    return data if isinstance(data, dict) else {}


def write_config(workspace, data: dict) -> None:
    if workspace is not None:
        WorkspaceJson(workspace, CONFIG_RELATIVE).write(data)


@dataclass
class OpsStack:
    """All operations services for one workspace."""

    workspace: object
    store: OpsStore
    registry: ConnectorRegistry
    policies: PolicyEngine
    audit: AuditLog
    outbox: OfflineQueue
    engine: ActionEngine
    runtime: OperationsRuntime
    sign: object
    transport: object
    simulated: bool = True
    gateway_url: str = ""
    notes: list[str] = field(default_factory=list)

    # -- mode ------------------------------------------------------------
    def reconfigure(self, *, simulated: bool, gateway_url: str = "") -> None:
        """Switch between simulation and a live gateway without losing records."""
        if not simulated and not gateway_url:
            raise NotConfigured("A live OfficeMindSign gateway address is required.")
        if simulated:
            self.sign = SimulatedNativeSystem()
            transport = SimulatedTransport()
            self.registry.allow_network = False
        else:
            self.sign = OfficeMindSignClient(gateway_url)
            transport = HttpTransport(self.workspace, self.registry.get)
            self.registry.allow_network = True
        self.transport = transport
        self.registry.transport = transport
        self.engine.sign = self.sign
        self.engine.transport = transport
        self.simulated = simulated
        self.gateway_url = gateway_url
        self.notes = [SIMULATION_NOTE if simulated else LIVE_NOTE]

    def configure(self, *, simulated: bool, gateway_url: str = "") -> None:
        self.reconfigure(simulated=simulated, gateway_url=gateway_url)
        write_config(self.workspace, {"simulated": simulated, "gateway_url": gateway_url})

    # -- convenience -----------------------------------------------------
    def connector_kinds(self) -> tuple[str, ...]:
        from ..ops import kinds
        return kinds()

    def capabilities(self, connector_id: str) -> list[dict]:
        return self.registry.capabilities(connector_id)

    def pending_authorizations(self) -> list[dict]:
        return [p for p in self.store.proposals.list()
                if p.get("status") == "awaiting_authorization"]

    def test_connector(self, connector_id: str) -> dict:
        """Test one connector. In simulation nothing live is contacted."""
        if self.simulated:
            return self.registry.test(connector_id, probe=self._simulated_probe)
        return self.registry.test(connector_id)

    @staticmethod
    def _simulated_probe(record: dict) -> dict:
        return {"ok": True, "detail": "Simulation: routing settings are complete. "
                                      "OfficeMind contacted no live system."}

    def simulate_approval(self, proposal: dict) -> str:
        """Ask the simulated native system for an approval. Simulation mode only."""
        if not self.simulated:
            raise ConnectorError("Simulated approvals are not available in live mode.")
        request_id = proposal.get("native_request_id", "")
        if not request_id:
            raise ConnectorError("This proposal has no native request. Prepare it again.")
        answer = self.sign.authorize(request_id, decided_by="simulation")
        reference = answer.get("reference", "")
        if not reference:
            raise ConnectorError("The simulated system did not return a reference.")
        return reference


class OpsService:
    """One operations stack for one workspace, imported integrations and helpers."""

    def __init__(self, workspace, *, generate=None, clock=None):
        self.workspace = workspace
        config = read_config(workspace)
        gateway_url = str(config.get("gateway_url") or "").strip()
        simulated = bool(config.get("simulated", True)) or not gateway_url
        store = OpsStore(workspace)
        registry = ConnectorRegistry(store, clock=clock)
        transport = SimulatedTransport()
        sign = SimulatedNativeSystem(clock=clock) if simulated else OfficeMindSignClient(gateway_url)
        policies = PolicyEngine(store, clock=clock)
        audit = AuditLog(store, clock=clock)
        outbox = OfflineQueue(store, clock=clock)
        drafts = DraftStore(store, clock=clock)
        engine = ActionEngine(store, registry, sign, policies=policies, audit=audit,
                              outbox=outbox, drafts=drafts, transport=transport, clock=clock)
        self.stack = OpsStack(
            workspace=workspace, store=store, registry=registry, policies=policies,
            audit=audit, outbox=outbox, engine=engine,
            runtime=OperationsRuntime(engine, generate=generate), sign=sign,
            transport=transport, simulated=simulated, gateway_url=gateway_url,
            notes=[SIMULATION_NOTE if simulated else LIVE_NOTE])
        self.stack.reconfigure(simulated=simulated, gateway_url=gateway_url)

    # -- identity --------------------------------------------------------
    def employee_id(self) -> str:
        profile = (getattr(self.workspace, "header", {}) or {}).get("profile") or {}
        return str(profile.get("email") or profile.get("name") or "local_employee")

    # -- connectors ------------------------------------------------------
    def add_connector(self, name: str, kind: str, config: dict, granted=None,
                      limits: Limits | None = None, description: str = "",
                      connection_id: str = "", source_integration: str = "") -> dict:
        record = self.stack.registry.add(
            name, kind, config, granted=granted, limits=limits, description=description,
            connection_id=connection_id, source_integration=source_integration)
        return record

    def update_connector(self, connector_id: str, **changes) -> dict:
        return self.stack.registry.update(connector_id, **changes)

    def remove_connector(self, connector_id: str) -> None:
        self.stack.registry.remove(connector_id)

    def import_integrations(self, integrations) -> dict:
        """Register existing integrations as governed connectors, once each.

        Only routing fields are copied. Credentials stay in the connection vault and
        the new connector starts with read access only.
        """
        added, skipped, renamed = [], [], []
        existing = {str(c.get("source_integration") or "") for c in self.stack.registry.list()}
        names = {c["name"].casefold() for c in self.stack.registry.list()}
        for record in integrations or []:
            source_id = str(record.get("id") or "")
            if not source_id or source_id in existing:
                continue
            try:
                kind = kind_for_type(record.get("type", "Custom"))
            except ConnectorError:
                skipped.append({"name": record.get("name", ""), "reason": "No operations kind."})
                continue
            name = str(record.get("name") or "Integration").strip()
            if name.casefold() in names:
                name = f"{name} (operations)"
                renamed.append(name)
            try:
                spec = spec_for_kind(kind)
                added.append(self.add_connector(
                    name, kind, config_from_integration(record),
                    granted=[spec.scope_for("read")]
                    if spec.scope_for("read") else [],
                    description=record.get("description", ""),
                    connection_id=source_id, source_integration=source_id))
                names.add(name.casefold())
            except ConnectorError as exc:
                skipped.append({"name": name, "reason": str(exc)})
        return {"added": added, "skipped": skipped, "renamed": renamed}

    # -- authorization ---------------------------------------------------
    def simulate_approval(self, proposal: dict) -> str:
        return self.stack.simulate_approval(proposal)

    # -- mode ------------------------------------------------------------
    def set_mode(self, *, simulated: bool, gateway_url: str = "") -> None:
        self.stack.configure(simulated=simulated, gateway_url=gateway_url)

    # -- direct candidate validation for the UI -------------------------
    @staticmethod
    def validate_connector(name, kind, config, granted, limits, other_names, connection_id=""):
        return validate_connector(name, kind, config, granted, limits, other_names)
