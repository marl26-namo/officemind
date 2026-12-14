"""Trigger nodes: the places a run starts.

The special behaviour of a trigger (sample data, a schedule, an incoming webhook) is
in the existing executor. The classes here give each trigger a name and a place in
the registry.
"""
from __future__ import annotations

from .events import DatabaseEventTriggerNode, EmailTriggerNode
from .files import FileTrigger
from .manual import ManualTrigger
from .schedule import ScheduleTrigger
from .webhook import WebhookTrigger

__all__ = ["DatabaseEventTriggerNode", "EmailTriggerNode", "FileTrigger", "ManualTrigger",
           "ScheduleTrigger", "WebhookTrigger"]
