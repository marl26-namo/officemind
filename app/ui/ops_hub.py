"""The application's shared Operations stack.

One :class:`OpsService` per open workspace, plus a Qt signal so the Integrations
manager, the Action Centre and the AI assistant stay in step. Integrations the
person adds are imported here as governed connectors.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..services.ops_service import OpsService
from ..services.workspace import Workspace
from .integration_hub import get_hub


class OpsHub(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace | None = None):
        super().__init__()
        self.use_workspace(workspace, announce=False)

    def use_workspace(self, workspace: Workspace | None, announce: bool = True) -> None:
        self.workspace = workspace
        self.service = OpsService(workspace)
        self.sync(announce=False)
        if announce:
            self.changed.emit()

    @property
    def stack(self):
        return self.service.stack

    def sync(self, announce: bool = True) -> dict:
        """Import integrations that are not yet governed connectors."""
        result = self.service.import_integrations(get_hub().custom_items())
        if announce and (result["added"] or result["skipped"]):
            self.changed.emit()
        return result

    def notify(self) -> None:
        self.changed.emit()


_hub: OpsHub | None = None


def get_ops_hub() -> OpsHub:
    global _hub
    if _hub is None:
        _hub = OpsHub()
    return _hub


def bind_ops_workspace(workspace: Workspace | None) -> OpsHub:
    hub = get_ops_hub()
    hub.use_workspace(workspace)
    return hub
