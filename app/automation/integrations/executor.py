"""Run one integration action with clear checks, timeouts and errors.

Order of work:

1. find the integration and the action in the registry;
2. check the inputs the action needs;
3. check the connection settings;
4. sign in (and refresh the sign-in when the service says it expired);
5. run the action through the shared HTTP client;
6. return a standard result for the workflow, or raise one clear error.

A workflow node calls this class; it never calls an integration directly. So the
same rules (checks, timeout, retries, error text) apply to every app.

Plain Python, no Qt.
"""
from __future__ import annotations

import json

from .base import (ActionError, AuthError, CredentialError, IntegrationError,
                   IntegrationResult, IntegrationTimeout, ServiceError)
from .http import HttpClient
from .registry import IntegrationRegistry, default_registry

_EMPTY = (None, "")


class IntegrationExecutor:
    def __init__(self, registry: IntegrationRegistry | None = None, http: HttpClient | None = None,
                 timeout: float = 30, retries: int = 2, transport=None):
        self.registry = registry or default_registry()
        self.http = http or HttpClient(transport=transport, timeout=timeout, retries=retries)

    # -- checks
    def _find(self, integration_key: str, action_key: str):
        integration = self.registry.get(integration_key)
        if integration is None:
            raise ActionError(f"'{integration_key}' is not an installed integration.")
        action = integration.action(action_key)
        if action is None:
            names = ", ".join(a.name for a in integration.actions())
            raise ActionError(f"{integration.name} has no action '{action_key}'. "
                              f"Choose one of: {names or 'none (this app has no actions)'}.")
        return integration, action

    @staticmethod
    def _clean_inputs(action, values: dict) -> dict:
        values = dict(values or {})
        out = {}
        for field in action.inputs:
            raw = values.get(field.key, field.default)
            if raw in _EMPTY or (isinstance(raw, str) and not raw.strip()):
                if field.required:
                    raise ActionError(f"'{field.label}' is needed for {action.name}.")
                out[field.key] = "" if field.kind == "text" else None
                continue
            kind = field.kind
            try:
                if kind == "number":
                    number = float(raw)
                    out[field.key] = int(number) if number.is_integer() else number
                elif kind == "boolean":
                    out[field.key] = (raw if isinstance(raw, bool)
                                      else str(raw).strip().lower() in ("1", "true", "yes", "on"))
                elif kind == "json":
                    out[field.key] = raw if isinstance(raw, (dict, list)) else json.loads(raw)
                elif kind == "select":
                    text = str(raw)
                    allowed = [str(o) for o in field.options]
                    if allowed and text not in allowed:
                        raise ActionError(f"'{field.label}' must be one of: "
                                          f"{', '.join(allowed)}.")
                    out[field.key] = text
                else:
                    out[field.key] = raw
            except ValueError:
                raise ActionError(f"'{field.label}' must be valid JSON.") from None
        return out

    # -- run
    def run(self, integration_key: str, action_key: str, inputs: dict | None = None,
            credentials: dict | None = None, context: dict | None = None,
            dry_run: bool = False) -> IntegrationResult:
        integration, action = self._find(integration_key, action_key)
        clean = self._clean_inputs(action, inputs or {})
        credentials = dict(credentials or {})
        problems = integration.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        if dry_run:
            return IntegrationResult(True, integration.key, action.key, data=clean,
                                     note=f"Test run: {action.name} was not sent.",
                                     dry_run=True)
        auth = integration.authenticate(credentials)
        # The action sees the run data plus the connection details it needs.
        run_context = {**(context or {}), **auth}
        try:
            data = integration.execute(action.key, clean, run_context, self.http)
        except ServiceError as exc:
            if exc.status in (401, 403):
                refreshed = self._refresh(integration, credentials)
                if refreshed is not None:
                    auth = integration.authenticate(refreshed)
                    run_context = {**(context or {}), **auth}
                    try:
                        data = integration.execute(action.key, clean, run_context,
                                                   self.http)
                    except ServiceError as second:
                        raise self._service_error(second) from None
                else:
                    raise self._service_error(exc) from None
            else:
                raise self._service_error(exc) from None
        except AuthError:
            raise
        except IntegrationTimeout as exc:
            raise IntegrationTimeout(str(exc)) from None
        except IntegrationError:
            raise
        except Exception as exc:                            # noqa: BLE001 - shown to a person
            raise IntegrationError(f"{integration.name} failed: {exc}") from exc
        note = f"{action.name} done."
        return IntegrationResult(True, integration.key, action.key, data=data,
                                 status=200, note=note)

    @staticmethod
    def _refresh(integration, credentials: dict):
        try:
            return integration.refresh_credentials(credentials)
        except Exception:                                  # noqa: BLE001 - refresh is optional
            return None

    @staticmethod
    def _service_error(exc: ServiceError) -> IntegrationError:
        return ServiceError(str(exc), getattr(exc, "status", 0), getattr(exc, "data", None))

    # -- one action, without a workflow (used by tests and the connection check)
    def test(self, integration_key: str, action_key: str, inputs: dict | None = None,
             credentials: dict | None = None, dry_run: bool = True) -> dict:
        return self.run(integration_key, action_key, inputs, credentials, dry_run=dry_run).as_dict()


__all__ = ["IntegrationExecutor"]
