"""The integration registry: which integrations exist and what they can do.

The registry finds integration classes, so the engine asks for "gmail" and gets the
actions, the credential checks and the code, without importing Gmail anywhere.

Built-in integrations are discovered from the ``providers`` package: each module
declares an ``INTEGRATIONS`` tuple. A new integration can be added with one new module,
or plugged in at run time with ``register``. Nothing in the engine changes.

Plain Python, no Qt.
"""
from __future__ import annotations

import importlib
import pkgutil


class IntegrationRegistry:
    def __init__(self):
        self._items: dict[str, object] = {}
        self._actions: dict[str, tuple] = {}

    def register(self, integration) -> object:
        """Add one integration. The newest registration for a key wins."""
        key = str(getattr(integration, "key", "") or "").strip()
        if not key:
            raise ValueError("An integration needs a key.")
        if not getattr(integration, "name", ""):
            raise ValueError(f"The integration '{key}' needs a name.")
        self._items[key] = integration
        self._actions.pop(key, None)
        return integration

    def unregister(self, key: str) -> None:
        self._items.pop(str(key), None)
        self._actions.pop(str(key), None)

    def get(self, key: str):
        return self._items.get(str(key))

    def actions(self, key: str) -> tuple:
        integration = self.get(key)
        if integration is None:
            return ()
        if key not in self._actions:
            self._actions[key] = tuple(integration.actions())
        return self._actions[key]

    def action(self, key: str, action_key: str):
        return next((a for a in self.actions(key) if a.key == str(action_key)), None)

    def keys(self) -> list[str]:
        return sorted(self._items)

    def all(self) -> list:
        return [self._items[k] for k in self.keys()]

    def known(self, key: str) -> bool:
        return str(key) in self._items

    # -- discovery
    def discover(self, package: str = "") -> "IntegrationRegistry":
        """Import every module of a package and register its ``INTEGRATIONS``."""
        package = package or f"{__package__}.providers"
        module = importlib.import_module(package)
        for info in pkgutil.iter_modules(module.__path__):
            loaded = importlib.import_module(f"{package}.{info.name}")
            for integration in getattr(loaded, "INTEGRATIONS", ()):
                self.register(integration)
        return self

    def __len__(self) -> int:
        return len(self._items)


_DEFAULT: IntegrationRegistry | None = None


def default_registry() -> IntegrationRegistry:
    """The registry with every integration that ships with OfficeMind."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = IntegrationRegistry().discover()
    return _DEFAULT


__all__ = ["IntegrationRegistry", "default_registry"]
