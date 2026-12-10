"""OfficeMindSign gateway: a bridge to a system's own sign-in and approval process.

OfficeMindSign is **not** an employee directory, an approval hierarchy or an
authorisation database. The integrated system stays responsible for identity,
permissions, approval decisions and authorization. The gateway only:

* starts the employee's interaction with the system's native sign-in or approval
  screen (an OAuth consent, an application prompt, a signing step);
* binds the system's answer to one operation and one exact payload hash;
* refuses a changed payload, an expired request, a reused reference or a decision
  that did not come from the native system.

No password, token or payload content is sent to the gateway. Only the operation
name and the payload hash leave OfficeMind.

``SimulatedNativeSystem`` stands in for a target system in tests and previews. It
is not production-ready and holds no records on disk.
``OfficeMindSignClient`` talks to a real OfficeMindSign gateway service.
"""
from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import timedelta

from .base import NotConfigured, OpsError, assert_no_secrets, iso, now, parse_iso
from .store import new_id

DEFAULT_TTL = timedelta(minutes=10)


class AuthorizationRejected(OpsError):
    """The native system did not authorize this exact operation and payload."""


# Older name kept so existing imports keep working.
SignatureRejected = AuthorizationRejected
ApprovalRejected = AuthorizationRejected


@dataclass(frozen=True)
class Interaction:
    """What the employee must open to sign in or approve inside the native system."""
    request_id: str
    native_system: str
    url: str
    mode: str
    expires: str

    def as_dict(self) -> dict:
        return {"request_id": self.request_id, "native_system": self.native_system,
                "url": self.url, "mode": self.mode, "expires": self.expires}


class SimulatedNativeSystem:
    """A local stand-in for a target system's own login and approval. Tests only.

    It keeps pending requests in memory. It stores no employee record, role or
    approval policy: the simulated system simply answers yes or no.
    """

    def __init__(self, ttl: timedelta = DEFAULT_TTL, clock=None):
        self.ttl, self.clock = ttl, clock
        self.production_ready = False
        self._requests: dict[str, dict] = {}

    def begin(self, *, connector_id: str, system: str, operation: str, payload_hash: str,
              employee_id: str, summary: str = "") -> dict:
        """Start the interaction the employee completes inside the native system."""
        if not payload_hash:
            raise AuthorizationRejected("An authorization needs the operation payload hash.")
        request_id = new_id("nreq")
        current = now(self.clock)
        record = {
            "request_id": request_id, "connector_id": connector_id, "system": system or connector_id,
            "operation": operation, "payload_hash": payload_hash, "employee_id": employee_id,
            "summary": str(summary)[:300], "started": iso(current),
            "expires": iso(current + self.ttl), "reference": "", "decided_by": "",
            "decided_at": "",
        }
        self._requests[request_id] = record
        return {"request_id": request_id, "native_system": record["system"],
                "status": "awaiting_native_decision",
                "interaction": Interaction(
                    request_id, record["system"],
                    f"native-sim://{record['system']}/authorize?request={request_id}",
                    "employee_sign_in", record["expires"]).as_dict()}

    def decide(self, request_id: str, *, approve: bool = True,
               decided_by: str = "") -> dict:
        """Simulate the native system's own approval answer."""
        record = self._requests.get(request_id)
        if record is None:
            raise AuthorizationRejected("The native system does not know this request.")
        if parse_iso(record["expires"]) <= now(self.clock):
            raise AuthorizationRejected("The native request has expired.")
        if not approve:
            record["decision"] = "rejected"
            record["reference"] = ""
            return {"request_id": request_id, "decision": "rejected", "reference": ""}
        record["decision"] = "approved"
        record["reference"] = "nref_" + secrets.token_hex(12)
        record["decided_by"] = decided_by or record["employee_id"]
        record["decided_at"] = iso(now(self.clock))
        return {"request_id": request_id, "decision": "approved",
                "reference": record["reference"]}

    def authorize(self, request_id: str, *, decided_by: str = "") -> dict:
        """Shortcut for a positive native decision."""
        return self.decide(request_id, approve=True, decided_by=decided_by)

    def verify(self, reference, *, operation: str, payload_hash: str,
               connector_id: str = "", employee_id: str = "") -> dict:
        """Check the native system's reference against this exact operation."""
        ref = reference.get("reference", "") if isinstance(reference, dict) else str(reference)
        record = next((r for r in self._requests.values()
                       if r.get("reference") and r["reference"] == ref), None)
        if record is None:
            raise AuthorizationRejected("The native system did not authorize this operation.")
        if record.get("decision") != "approved":
            raise AuthorizationRejected("The native system rejected this operation.")
        if record.get("used"):
            raise AuthorizationRejected("This native authorization was already used.")
        if parse_iso(record["expires"]) <= now(self.clock):
            raise AuthorizationRejected("This native authorization has expired.")
        if record.get("operation") != operation:
            raise AuthorizationRejected("This authorization is for a different operation.")
        if record.get("payload_hash") != payload_hash:
            raise AuthorizationRejected("The payload changed after the native approval.")
        if connector_id and record.get("connector_id") and record["connector_id"] != connector_id:
            raise AuthorizationRejected("This authorization is for a different system.")
        if employee_id and record.get("employee_id") != employee_id:
            raise AuthorizationRejected("This authorization belongs to a different employee.")
        record["used"] = True
        record["used_at"] = iso(now(self.clock))
        return {"reference": ref, "native_system": record["system"],
                "decision_source": "native_system", "decided_by": record["decided_by"],
                "decided_at": record["decided_at"], "employee_id": record["employee_id"]}

    # ---- compatibility for callers written against the earlier test bridge
    def issue(self, *, employee_id: str, operation: str, payload_hash: str,
              employee_name: str = "", role: str = "", method: str = "native", **_):
        started = self.begin(connector_id="", system="", operation=operation,
                             payload_hash=payload_hash, employee_id=employee_id)
        decided = self.decide(started["request_id"], decided_by=employee_name or employee_id)
        return {"id": decided["reference"], "employee_id": employee_id,
                "employee_name": employee_name, "role": role, "operation": operation,
                "payload_hash": payload_hash, "method": method,
                "signed_at": iso(now(self.clock))}

    def revoke(self, reference: str) -> None:
        for record in self._requests.values():
            if record.get("reference") == reference:
                record["decision"] = "revoked"
                record["reference"] = ""


# Older test name kept for compatibility. Never use this in production.
LocalSignBridge = SimulatedNativeSystem


class OfficeMindSignClient:
    """Gateway client. It forwards the employee to the native system and checks the answer."""

    def __init__(self, base_url: str, token_provider=None, transport=None, timeout: int = 15):
        self.base_url = base_url.rstrip("/")
        self.token_provider = token_provider or (lambda: "")
        self.transport, self.timeout = transport, timeout
        self.production_ready = True

    def _post(self, path: str, body: dict) -> dict:
        assert_no_secrets(body, "gateway request")
        url = f"{self.base_url}{path}"
        if self.transport is not None:
            result = self.transport({"method": "POST", "url": url, "body": body})
            status = getattr(result, "status", 200)
            data = getattr(result, "body", None)
        else:
            if not self.base_url:
                raise NotConfigured("No OfficeMindSign gateway address is set.")
            request = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"), method="POST",
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.token_provider()}"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as answer:  # noqa: S310
                    status, data = answer.status, json.loads(answer.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                status, data = exc.code, {"error": exc.reason}
            except (urllib.error.URLError, OSError, ValueError) as exc:
                raise NotConfigured(f"The OfficeMindSign gateway was not reached: {exc}") from exc
        if int(status) not in (200, 201, 202):
            raise AuthorizationRejected(f"OfficeMindSign refused the request (HTTP {status}).")
        if not isinstance(data, dict):
            raise AuthorizationRejected("OfficeMindSign returned an unreadable answer.")
        return data

    def begin(self, *, connector_id: str, system: str, operation: str, payload_hash: str,
              employee_id: str, summary: str = "") -> dict:
        """Ask the gateway to open the native system's own sign-in or approval step."""
        data = self._post("/v1/gateway/requests", {
            "connector_id": connector_id, "native_system": system, "operation": operation,
            "payload_hash": payload_hash, "employee_id": employee_id,
            "summary": str(summary)[:300]})
        if not data.get("request_id") or not data.get("interaction"):
            raise AuthorizationRejected("The gateway did not return a native sign-in step.")
        return data

    def verify(self, reference, *, operation: str, payload_hash: str,
               connector_id: str = "", employee_id: str = "") -> dict:
        """Confirm with the gateway that the native system approved this exact payload."""
        ref = reference.get("reference", "") if isinstance(reference, dict) else str(reference)
        if not ref:
            raise AuthorizationRejected("No native authorization reference was given.")
        data = self._post("/v1/gateway/verify", {
            "reference": ref, "connector_id": connector_id, "operation": operation,
            "payload_hash": payload_hash, "employee_id": employee_id})
        if not data.get("authorized"):
            raise AuthorizationRejected(
                str(data.get("reason") or "The native system did not authorize this operation."))
        if data.get("decision_source") not in ("native_system", "native"):
            raise AuthorizationRejected("The decision did not come from the native system.")
        if data.get("payload_hash") and data["payload_hash"] != payload_hash:
            raise AuthorizationRejected("The payload changed after the native approval.")
        return {"reference": ref, "native_system": data.get("native_system", ""),
                "decision_source": "native_system",
                "decided_by": data.get("decided_by", ""),
                "decided_at": data.get("decided_at", ""),
                "employee_id": data.get("employee_id", employee_id)}
