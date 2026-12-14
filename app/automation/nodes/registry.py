"""The list of node kinds the engine can run.

The registry answers one question: which class runs a node of this type? It looks
for an exact type first, then for a class that handles the node's settings form
(its *profile*). A type nobody knows still gets a node: the old executor reports it
as skipped, exactly as before.

A new integration is one ``register`` call (or one class with a ``profile``) and no
change to the engine.
"""
from __future__ import annotations

from ...services import node_config as nc
from .actions import (AgentNode, ChannelEmailNode, ChannelMessageNode, EmailNode,
                      ExcelNode, MailboxNode, PdfNode, TaskNode, WordNode)
from .ai import AIClassifyNode, AIExtractNode, AIGenerateNode, AISummarizeNode
from .base import BaseNode
from .data import (AggregateNode, ConvertJsonNode, DateTimeNode, EditFieldsNode,
                   MapDataNode, SetVariablesNode, SplitDataNode, TextNode)
from .integrations import DatabaseNode, HealthCheckNode, HttpNode, IntegrationNode
from .legacy import LegacyNode
from .logic import (ApprovalNode, CodeNode, CompareNode, ConditionNode, ErrorHandlerNode,
                    FilterNode, LoopNode, MergeNode, StopNode, SubWorkflowNode,
                    SwitchNode, WaitNode)
from .triggers import (DatabaseEventTriggerNode, EmailTriggerNode, FileTrigger,
                      ManualTrigger, ScheduleTrigger, WebhookTrigger)

BUILT_IN_NODES = (
    # triggers
    ManualTrigger, ScheduleTrigger, WebhookTrigger, EmailTriggerNode,
    DatabaseEventTriggerNode, FileTrigger,
    # actions
    TaskNode, EmailNode, MailboxNode, ChannelEmailNode, ChannelMessageNode,
    AgentNode, WordNode, PdfNode, ExcelNode,
    # logic
    ConditionNode, ApprovalNode, CodeNode, SwitchNode, MergeNode, FilterNode, LoopNode,
    WaitNode, CompareNode, StopNode, ErrorHandlerNode, SubWorkflowNode,
    # data transformation
    SetVariablesNode, EditFieldsNode, MapDataNode, ConvertJsonNode, AggregateNode,
    SplitDataNode, DateTimeNode, TextNode,
    # AI
    AIGenerateNode, AIExtractNode, AIClassifyNode, AISummarizeNode,
    # integrations and HTTP
    HttpNode, IntegrationNode, DatabaseNode, HealthCheckNode,
)


class NodeRegistry:
    def __init__(self):
        self._by_type: dict[str, type[BaseNode]] = {}
        self._by_profile: dict[str, type[BaseNode]] = {}

    def register(self, node_class: type[BaseNode]) -> type[BaseNode]:
        """Add a node kind. The first class for a profile wins."""
        if not issubclass(node_class, BaseNode):
            raise TypeError(f"{node_class!r} is not a BaseNode.")
        if node_class.type:
            self._by_type[node_class.type] = node_class
        if node_class.profile:
            self._by_profile.setdefault(node_class.profile, node_class)
        return node_class

    def register_all(self, classes) -> "NodeRegistry":
        for node_class in classes:
            self.register(node_class)
        return self

    def resolve(self, key: str) -> BaseNode:
        """The node object that runs a node of this type or catalog key."""
        node_class = self._by_type.get(str(key))
        if node_class is None:
            node_class = self._by_profile.get(nc.profile_for(str(key)))
        if node_class is None:
            if _is_integration(str(key)):
                from .integrations.actions import IntegrationActionNode
                return IntegrationActionNode(str(key))
            return LegacyNode(str(key))
        return node_class(str(key))

    def known(self, key: str) -> bool:
        return str(key) in self._by_type or nc.profile_for(str(key)) in self._by_profile

    @property
    def types(self) -> list[str]:
        return sorted(self._by_type)

    @property
    def profiles(self) -> list[str]:
        return sorted(self._by_profile)


def _is_integration(key: str) -> bool:
    """True for a key of the Phase 3 integration framework (Gmail, PostgreSQL ...)."""
    try:
        from ..integrations import default_registry
    except Exception:                      # the framework must not block old flows
        return False
    return default_registry().known(key)


_DEFAULT: NodeRegistry | None = None


def default_registry() -> NodeRegistry:
    """The registry with every node kind that ships with OfficeMind."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = NodeRegistry().register_all(BUILT_IN_NODES)
    return _DEFAULT
