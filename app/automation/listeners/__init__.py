"""Phase 8: triggers that listen, and the event dispatcher.

A workflow that is ``active`` listens for its events without anybody clicking Run:

* **webhook** – an HTTP request to the trigger's path;
* **email** – new mail in the project mailbox, filtered by sender or subject;
* **database** – a new, changed or deleted row, found with a saved cursor;
* **file** – a new or changed file in a watched folder;
* **schedule** – the clock, once per due minute.

The :class:`AutomationService` starts every listener, and every listener gives its
events to one :class:`EventDispatcher`. The dispatcher saves the event once, asks
the :class:`TriggerRegistry` which workflows want it, and queues a run per workflow.
Background workers run the workflows, so a slow workflow never holds an HTTP request.

Example::

    from app.automation.listeners import AutomationService

    service = AutomationService(workspace, port=8766).start()
    service.status()["listeners"]
    service.stop()

Run it alone, for a server or a Raspberry Pi::

    python -m app.automation.listeners /path/to/workspace --port 8766

Plain Python, no Qt.
"""
from __future__ import annotations

from .database import DatabaseWatcher, WatchError
from .dispatcher import EventDispatcher, event_key
from .files import FolderWatcher
from .mail import MailWatcher
from .registry import TriggerRegistry, is_live
from .service import AutomationService
from .webhooks import WebhookListener

__all__ = ["AutomationService", "DatabaseWatcher", "WatchError", "EventDispatcher",
           "event_key", "FolderWatcher", "MailWatcher", "TriggerRegistry", "is_live",
           "WebhookListener"]
