"""The trigger registry: which workflow listens for which kind of event.

A workflow starts by itself only when it has a trigger node and its status is
``active`` (or ``running``). This class reads the saved ``.flow`` files, turns every
trigger node into one *subscription* and answers the listeners' questions:

* Does a webhook request for ``/hooks/orders`` belong to a workflow?
* Which workflows want a new email from this sender?
* Which database triggers must be polled, and how often?
* Which clock triggers are due?

Nothing here runs a workflow. The registry only says *who is interested*; the
dispatcher queues the run and a worker executes it.

Plain Python, no Qt.
"""
from __future__ import annotations

import re
from pathlib import Path

# Node types that start a run. A trigger node with the ``trigger`` flag also counts.
TRIGGER_TYPES = ("manual", "schedule", "webhook", "email_trigger", "db_event", "file_event")

# The event source each trigger type listens to.
KINDS = {"manual": "manual", "schedule": "schedule", "webhook": "webhook",
         "email_trigger": "email", "db_event": "database", "file_event": "file"}

LIVE_STATUSES = ("active", "running")
DEFAULT_POLL = 30


def is_live(flow: dict | None) -> bool:
    """True when a workflow may start by itself (see ``runtime.manager.is_live``)."""
    if not isinstance(flow, dict):
        return False
    return str(flow.get("status") or "active").strip().lower() in LIVE_STATUSES


def is_trigger_node(node: dict) -> bool:
    kind = str(node.get("type") or "")
    return kind in TRIGGER_TYPES or (bool(node.get("trigger")) and kind in TRIGGER_TYPES)


def webhook_path(node: dict) -> str:
    """The full path a webhook request must use for this trigger node."""
    config = node.get("config") or {}
    path = str(config.get("path") or "").strip()
    if not path:
        return f"/hooks/{node.get('id') or 'trigger'}"
    return path if path.startswith("/") else "/" + path


def poll_seconds(config: dict, default: int = DEFAULT_POLL) -> int:
    try:
        return max(5, min(3600, int(float(str(config.get("poll_seconds", default)).strip()))))
    except (TypeError, ValueError):
        return default


class TriggerRegistry:
    """Every trigger of every workflow, refreshed from the saved files."""

    def __init__(self, workspace=None, *, store=None):
        self.workspace = workspace
        self.store = store
        self._flows: dict[str, dict] = {}
        self._stems: dict[str, str] = {}
        self._subs: list[dict] = []
        self.error = ""

    # -- reading ---------------------------------------------------------
    def refresh(self, flows: list[dict] | None = None) -> list[dict]:
        """Rebuild every subscription from the workflows (or from ``flows``)."""
        self._flows, self._stems, self.error = {}, {}, ""
        if flows is None:
            flows = self._load_flows()
        self._subs = []
        for flow in flows:
            if not isinstance(flow, dict):
                continue
            flow_id = str(flow.get("id") or "")
            if not flow_id:
                continue
            self._flows[flow_id] = flow
            self._stems[flow_id] = str(flow.get("stem") or "")
            live = is_live(flow)
            for node in flow.get("nodes") or []:
                if not isinstance(node, dict) or not is_trigger_node(node):
                    continue
                kind = KINDS.get(str(node.get("type")), str(node.get("type")))
                config = node.get("config") or {}
                subs = self._subscriptions_for(flow, node, kind, config, live)
                self._subs.extend(subs)
        if self.store is not None:
            try:
                self.store.save_subscriptions(self._subs)
            except Exception:                # a busy database must not stop the listeners
                pass
        return self._subs

    def _load_flows(self) -> list[dict]:
        if self.workspace is None:
            return []
        out = []
        try:
            stems = self.workspace.flow_stems()
        except Exception as exc:             # noqa: BLE001 - reported, not raised
            self.error = str(exc)
            return []
        for stem in stems:
            try:
                flow = self.workspace.load_flow(stem)
            except Exception:                # one bad file must not hide the rest
                continue
            if isinstance(flow, dict):
                out.append({**flow, "stem": stem})
        return out

    @staticmethod
    def _subscriptions_for(flow: dict, node: dict, kind: str, config: dict,
                           live: bool) -> list[dict]:
        """One subscription per trigger, or one per watched table or folder."""
        base = {
            "id": f"{flow.get('id')}:{node.get('id')}",
            "flow_id": str(flow.get("id") or ""),
            "flow_name": str(flow.get("name") or "Workflow"),
            "stem": str(flow.get("stem") or ""),
            "node_id": str(node.get("id") or ""),
            "node_name": str(node.get("name") or node.get("type") or "Trigger"),
            "kind": kind,
            "type": str(node.get("type") or ""),
            "status": "active" if live else "paused",
            "active": bool(live),
            "config": dict(config),
        }
        if kind == "webhook":
            base["key"] = webhook_path(node)
            methods = [str(m).upper() for m in config.get("methods") or ["POST"]]
            base["detail"] = f"{'/'.join(methods) or 'POST'} {base['key']}"
            return [base]
        if kind == "database":
            table = str(config.get("table") or "").strip()
            base["key"] = table or str(config.get("query") or "query")
            event = str(config.get("event") or "New row")
            base["detail"] = f"{event} · {base['key']}"
            return [base]
        if kind == "email":
            sender = str(config.get("from_contains") or "").strip()
            subject = str(config.get("subject_contains") or "").strip()
            base["key"] = sender or "any sender"
            parts = [f"from {sender}" if sender else "",
                     f"subject {subject}" if subject else ""]
            base["detail"] = " · ".join(part for part in parts if part) or "any new mail"
            return [base]
        if kind == "file":
            folder = str(config.get("folder") or "").strip()
            base["key"] = folder
            base["detail"] = str(config.get("events") or "New file")
            return [base]
        base["key"] = "manual"
        base["detail"] = "Run when clicked"
        return [base]

    # -- questions -------------------------------------------------------
    def flows(self, live_only: bool = False) -> list[dict]:
        values = list(self._flows.values())
        return [flow for flow in values if is_live(flow)] if live_only else values

    def flow(self, flow_id: str) -> dict | None:
        return self._flows.get(str(flow_id))

    def stem_for(self, flow_id: str) -> str:
        return self._stems.get(str(flow_id), "")

    def subscriptions(self, *, kind: str = "", active_only: bool = False) -> list[dict]:
        out = self._subs
        if kind:
            out = [s for s in out if s.get("kind") == kind]
        if active_only:
            out = [s for s in out if s.get("active")]
        return out

    def listeners(self) -> list[dict]:
        """One short line per subscription, for the monitoring screen."""
        return [{"id": s["id"], "flow": s["flow_name"], "flow_id": s["flow_id"],
                 "node": s["node_name"], "kind": s["kind"], "key": s["key"],
                 "status": s["status"], "detail": s["detail"]} for s in self._subs]

    def webhook_for(self, path: str, method: str = "POST") -> list[dict]:
        """The active webhook triggers that accept this request."""
        wanted = str(path or "").split("?")[0].rstrip("/") or "/"
        method = str(method or "POST").upper()
        out = []
        for sub in self.subscriptions(kind="webhook", active_only=True):
            routes = {str(sub["key"]).rstrip("/") or "/",
                      f"/hooks/{sub['node_id']}".rstrip("/"),
                      f"/hooks/{sub['flow_id']}/{sub['node_id']}".rstrip("/")}
            if wanted not in routes:
                continue
            methods = [str(m).upper() for m in sub["config"].get("methods") or ["POST"]]
            if method not in methods and "ANY" not in methods:
                continue
            out.append(sub)
        return out

    def email(self) -> list[dict]:
        return self.subscriptions(kind="email", active_only=True)

    def database(self) -> list[dict]:
        return self.subscriptions(kind="database", active_only=True)

    def files(self) -> list[dict]:
        return self.subscriptions(kind="file", active_only=True)

    def schedule(self) -> list[dict]:
        return self.subscriptions(kind="schedule", active_only=True)

    def routes(self) -> list[str]:
        """Every path the webhook listener answers, for the monitoring screen."""
        return sorted({str(s["key"]) for s in self.subscriptions(kind="webhook", active_only=True)})

    # -- activation ------------------------------------------------------
    def activate(self, stem: str, on: bool = True) -> dict | None:
        """Set a saved workflow to active or paused and rebuild the registry."""
        if self.workspace is None or not stem:
            return None
        flow = self.workspace.load_flow(stem)
        flow["status"] = "active" if on else "paused"
        self.workspace.save_flow(stem, flow)
        self.refresh()
        return flow


def folder_exists(path) -> bool:
    try:
        return Path(path).is_dir()
    except (OSError, TypeError):
        return False


def valid_identifier(name: str) -> bool:
    """A table or column name that is safe to put in a query, unquoted."""
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name or "")))


__all__ = ["TriggerRegistry", "TRIGGER_TYPES", "KINDS", "is_live", "is_trigger_node",
           "webhook_path", "poll_seconds", "valid_identifier", "folder_exists"]
