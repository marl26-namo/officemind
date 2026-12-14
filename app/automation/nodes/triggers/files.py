"""The file trigger: the node half of the folder listener.

The listening itself is in :mod:`app.automation.listeners.files`. This class gives
the trigger a name, a settings form and a place in the registry, exactly like the
manual, schedule and webhook triggers. A manual run of a workflow that starts with a
file trigger uses the sample data on the trigger.
"""
from __future__ import annotations

from ..legacy import LegacyNode


class FileTrigger(LegacyNode):
    type = "file_event"
    profile = "file_event"
    category = "trigger"
    title = "File trigger"
    description = "Start when a file arrives in a folder."


__all__ = ["FileTrigger"]
