"""One shared place for online apps and custom integrations.

The Integrations page and the workflow builder both talk to this hub, so adding
something in one place shows up in the other straight away and every added app /
custom integration is a workflow node. Its settings live, encrypted, in the
workspace folder (``integrations/``) so a backup carries them, database
connections included.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..services.integrations import (
    InstalledPlugins, IntegrationStore, WorkspaceJson, sync_catalog,
)
from ..services.workspace import Workspace
from .icons import clear_node_icon_cache


class IntegrationHub(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.use_workspace(workspace, announce=False)

    def use_workspace(self, workspace: Workspace | None, announce: bool = True) -> None:
        self.workspace = workspace
        if workspace is None:                 # nothing is persisted without a workspace
            self.store = IntegrationStore(_MemoryJson())
            self.plugins = InstalledPlugins(_MemoryJson())
        else:
            self.store = IntegrationStore(WorkspaceJson(workspace, "integrations/custom.json"))
            self.plugins = InstalledPlugins(WorkspaceJson(workspace, "integrations/apps.json"))
        self._publish()
        if announce:
            self.changed.emit()

    def _publish(self) -> None:
        from ..agents import channels
        try:
            config = channels.load_from_workspace(self.workspace)
        except Exception:                     # a project with no channels file yet
            config = None
        sync_catalog(self.store.items(), self.plugins.keys(), channel_config=config)
        clear_node_icon_cache()

    def refresh_channels(self) -> None:
        """Republish the nodes after Settings -> Channels was saved."""
        self._publish()
        self.changed.emit()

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

    # online apps
    def is_installed(self, key: str) -> bool:
        return self.plugins.is_installed(key)

    def set_installed(self, key: str, installed: bool) -> None:
        self.plugins.set_installed(key, installed)
        self._changed()


class _MemoryJson:
    """Keeps data in memory only; used before a workspace is open."""

    def __init__(self):
        self.path = None
        self._data = None

    def read(self, default):
        return default if self._data is None else self._data

    def write(self, data) -> None:
        self._data = data


_hub: IntegrationHub | None = None


def get_hub() -> IntegrationHub:
    global _hub
    if _hub is None:
        _hub = IntegrationHub()
    return _hub


def bind_workspace(workspace: Workspace | None) -> IntegrationHub:
    """Make the shared hub read and write the integrations of ``workspace``."""
    hub = get_hub()
    hub.use_workspace(workspace)
    return hub
