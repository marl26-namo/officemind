"""Gate that every tool call of a bundled MCP server passes through."""
from __future__ import annotations

import asyncio
import functools
import inspect
from typing import Any, Callable

from . import approvals, audit, policy


class AccessDenied(Exception):
    """Raised (and shown to the AI agent) when OfficeMind refuses a call."""


def _hint(annotations: Any, name: str) -> bool:
    if annotations is None:
        return False
    if isinstance(annotations, dict):
        return bool(annotations.get(name))
    return bool(getattr(annotations, name, False))


def classify(annotations: Any) -> str:
    """read-only tools are ``read``; ones flagged destructive are
    ``destructive``; everything else (unannotated) is a plain ``write``."""
    if _hint(annotations, "readOnlyHint"):
        return "read"
    if _hint(annotations, "destructiveHint"):
        return "destructive"
    return "write"


class Guard:
    def __init__(self, server_id: str, app_label: str, home=None):
        self.server_id, self.app_label, self.home = server_id, app_label, home
        self._session_grants: set[str] = set()

    def authorize(self, tool: str, category: str, args: dict[str, Any]) -> None:
        sp = policy.server_policy(policy.load_policy(self.home), self.server_id)
        summary = approvals.summarize_args(args)

        def record(outcome: str, reason: str = "") -> None:
            audit.log_event({"server": self.server_id, "tool": tool,
                             "category": category, "outcome": outcome,
                             "reason": reason, "args": summary}, self.home)

        mode = policy.decide_mode(sp, tool, category)
        if mode == "deny":
            record("denied", "policy")
            raise AccessDenied(f"'{tool}' is blocked by your OfficeMind permission policy.")
        problem = policy.check_paths(sp, args)
        if problem:
            record("denied", "path")
            raise AccessDenied(problem)
        if mode == "allow":
            record("allowed", "policy")
            return
        if tool in self._session_grants:
            record("allowed", "session grant")
            return
        outcome = approvals.request_approval(
            self.server_id, self.app_label, tool, category, args, home=self.home)
        if outcome == "approve":
            record("allowed", "approved by user")
        elif outcome == "approve_session":
            self._session_grants.add(tool)
            record("allowed", "approved for this session")
        elif outcome == "app_offline":
            record("denied", "OfficeMind not running")
            raise AccessDenied(
                f"'{tool}' needs approval, but OfficeMind is not running. Open OfficeMind "
                "and try again, or set this action to Allow under MCP Servers > Permissions.")
        elif outcome == "timeout":
            record("denied", "approval timed out")
            raise AccessDenied(f"No approval was given for '{tool}' in time, so it was not run.")
        else:
            record("denied", "rejected by user")
            raise AccessDenied(f"The user rejected '{tool}' in OfficeMind.")

    def wrap(self, fn: Callable, name: str, annotations: Any) -> Callable:
        category = classify(annotations)
        try:
            signature = inspect.signature(fn)
        except (TypeError, ValueError):
            signature = None

        def named_args(args, kwargs) -> dict[str, Any]:
            if signature is None or not args:
                return dict(kwargs)
            try:
                return dict(signature.bind_partial(*args, **kwargs).arguments)
            except TypeError:
                return dict(kwargs)

        def convert(exc: AccessDenied) -> Exception:
            try:  # FastMCP shows ToolError text to the agent as an error result
                from fastmcp.exceptions import ToolError
                return ToolError(str(exc))
            except ImportError:
                return PermissionError(str(exc))

        if asyncio.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def guarded(*args, **kwargs):
                loop = asyncio.get_running_loop()
                try:  # the approval wait polls, so keep it off the event loop
                    await loop.run_in_executor(
                        None, self.authorize, name, category, named_args(args, kwargs))
                except AccessDenied as exc:
                    raise convert(exc) from None
                return await fn(*args, **kwargs)
        else:
            @functools.wraps(fn)
            def guarded(*args, **kwargs):
                try:
                    self.authorize(name, category, named_args(args, kwargs))
                except AccessDenied as exc:
                    raise convert(exc) from None
                return fn(*args, **kwargs)
        return guarded


def install(mcp: Any, server_id: str, app_label: str, home=None) -> Guard:
    """Make every ``@mcp.tool(...)`` registered afterwards pass the gate."""
    guard = Guard(server_id, app_label, home)
    original = mcp.tool

    def tool(*args, **kwargs):
        if args and callable(args[0]):  # bare @mcp.tool
            fn = args[0]
            return original(guard.wrap(fn, fn.__name__, None), *args[1:], **kwargs)
        annotations = kwargs.get("annotations")
        explicit = kwargs.get("name") or (args[0] if args and isinstance(args[0], str) else None)
        decorate = original(*args, **kwargs)

        def apply(fn):
            return decorate(guard.wrap(fn, explicit or fn.__name__, annotations))
        return apply

    mcp.tool = tool
    return guard
