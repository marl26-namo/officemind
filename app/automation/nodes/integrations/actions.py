"""One workflow node that runs any integration action.

The node takes its app and its actions from the integration registry. So Gmail,
PostgreSQL, Airtel Money and a future app all use this one class, and the workflow
engine never changes when an app is added.

Plain Python, no Qt.
"""
from __future__ import annotations

from ...integrations import (ConnectionManager, IntegrationExecutor, IntegrationError,
                             default_registry)
from ...integrations.base import ActionError, CredentialError
from ..base import NodeResult
from ..common import SpecNode


def _integration(key: str):
    return default_registry().get(key)


class IntegrationActionNode(SpecNode):
    """Run one action of one installed integration."""

    profile = "integration_action"
    category = "action"

    def __init__(self, key: str = ""):
        super().__init__(key)
        integration = _integration(self.key)
        if integration is not None:
            self.title = integration.name
            self.description = integration.description
            self.category = "action"
            self.inputs = ("data",)
            self.outputs = ("result",)

    def validate(self, config: dict, node: dict | None = None) -> list[str]:
        integration = _integration(self.key)
        if integration is None:
            return [f"'{self.key}' is not an installed integration."]
        action = integration.action(config.get("action") or "")
        if action is None:
            return [f"Choose an action for {integration.name}."]
        problems = []
        if not str(config.get("connection_id") or "").strip():
            problems.append(f"Choose a connection for {integration.name}.")
        values = config.get("inputs") or {}
        for field in action.inputs:
            value = values.get(field.key, field.default)
            if field.required and (value in (None, "") or
                                   (isinstance(value, str) and not value.strip())):
                problems.append(f"{field.label} is needed for {action.name}.")
        return problems

    def execute(self, node, config, context, runtime):
        integration = _integration(self.key)
        if integration is None:
            raise IntegrationError(f"'{self.key}' is not an installed integration.")
        action = integration.action(config.get("action") or "")
        if action is None:
            raise ActionError(f"Choose an action for {integration.name}.")
        manager = ConnectionManager(getattr(runtime, "connections", None),
                                    getattr(runtime, "custom_lookup", None))
        try:
            credentials = manager.credentials(integration, config.get("connection_id") or "")
        except CredentialError as exc:
            raise ActionError(str(exc)) from None
        values = config.get("inputs") or {}
        inputs = {}
        for field in action.inputs:
            value = values.get(field.key, field.default)
            if isinstance(value, str):
                value = context.render(value)
            inputs[field.key] = value
        executor = IntegrationExecutor(transport=getattr(runtime, "transport", None))
        result = executor.run(self.key, action.key, inputs, credentials,
                              context.snapshot(), dry_run=bool(getattr(runtime, "dry_run", True)))
        name = action.save_as or "result"
        output = {name: result.data, "integration": integration.name,
                  "action": action.name}
        note = result.note or f"{integration.name}: {action.name} done."
        return NodeResult(output=output, note=note)


__all__ = ["IntegrationActionNode"]
