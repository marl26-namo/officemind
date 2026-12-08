"""One shared place for plugins and custom integrations.

The Plugins page, the Integrations page and the workflow builder all talk to
this hub, so adding something in one place shows up in the others straight
away and every installed plugin / custom integration is a workflow node.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Signal

from ..services.integrations import InstalledPlugins, IntegrationStore, sync_catalog
from .icons import clear_node_icon_cache


class IntegrationHub(QObject):
    changed = Signal()

    def __init__(self, root: Path):
        super().__init__()
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.store = IntegrationStore(root / "custom_integrations.json")
        self.plugins = InstalledPlugins(root / "installed_plugins.json")
        self._publish()

    def _publish(self) -> None:
        sync_catalog(self.store.items(), self.plugins.keys())
        clear_node_icon_cache()

    def _changed(self) -> None:
        self._publish()
        self.changed.emit()

    # custom integrations
    def custom_items(self) -> list[dict]:
        return self.store.items()

    def add_custom(self, name, type_name, description, values, icon="") -> dict:
        record = self.store.add(name, type_name, description, values, icon)
        self._changed()
        return record

    def update_custom(self, integration_id, name, type_name, description, values, icon="") -> dict:
        record = self.store.update(integration_id, name, type_name, description, values, icon)
        self._changed()
        return record

    def remove_custom(self, integration_id: str) -> None:
        self.store.remove(integration_id)
        self._changed()

    # online plugins
    def is_installed(self, key: str) -> bool:
        return self.plugins.is_installed(key)

    def set_installed(self, key: str, installed: bool) -> None:
        self.plugins.set_installed(key, installed)
        self._changed()


_hub: IntegrationHub | None = None


def get_hub() -> IntegrationHub:
    global _hub
    if _hub is None:
        root = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation))
        _hub = IntegrationHub(root)
    return _hub
