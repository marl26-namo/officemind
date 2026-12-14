"""Action nodes: plain work on data, mail, files and agents.

Each class names an existing behaviour. The work itself is in
``app.services.executor`` (mail, documents, tools) and stays unchanged.
"""
from __future__ import annotations

from .agent import AgentNode
from .document import ExcelNode, PdfNode, WordNode
from .email import ChannelEmailNode, ChannelMessageNode, EmailNode
from .mailbox import MailboxNode
from .task import TaskNode

__all__ = ["AgentNode", "ChannelEmailNode", "ChannelMessageNode", "EmailNode",
           "ExcelNode", "MailboxNode", "PdfNode", "TaskNode", "WordNode"]
