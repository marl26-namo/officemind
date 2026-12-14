"""The event dispatcher: the one door every trigger uses to start a workflow.

A listener (webhook, mailbox, database poller, folder watcher, clock) does three
things only: it detects an event, it builds a small dict, and it gives that dict to
:meth:`EventDispatcher.dispatch`. The dispatcher then:

1. gives the event a unique key and saves it, so a retried request or a poller that
   reads the same row twice never starts a second run;
2. asks the :class:`TriggerRegistry` which active workflows want it;
3. queues one run per workflow, with the payload as the starting data;
4. writes the outcome (queued, unmatched) back to the event log.

Nothing here runs a node. The work goes to the execution queue and a worker runs it.

Plain Python, no Qt.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

DUPLICATE = "duplicate"
UNMATCHED = "unmatched"
QUEUED = "queued"
FAILED = "failed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(value) -> str:
    try:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def event_key(event: dict) -> str:
    """A stable key for one event, used to refuse duplicates.

    A listener should set ``key`` itself when the source has its own identity (a
    Message-ID, a database row id, an HTTP ``X-Event-Id``). Without one, the key is
    made from the source and the payload, so two identical requests count once.
    """
    key = str(event.get("key") or "").strip()
    if key:
        return key
    source = str(event.get("source") or "event")
    where = "|".join(str(event.get(name) or "") for name in
                     ("path", "method", "table", "event_type", "folder"))
    return f"{source}:{_hash([where, event.get('payload')])}"


def trigger_meta(event: dict, event_id: str, source: str) -> dict:
    """What a workflow sees as ``{{trigger}}``: where the run came from."""
    return {"id": event_id, "source": source, "received": _now(),
            "path": event.get("path", ""), "method": event.get("method", ""),
            "table": event.get("table", ""), "event_type": event.get("event_type", ""),
            "folder": event.get("folder", ""), "sender": event.get("sender", ""),
            "subject": event.get("subject", "")}


class EventDispatcher:
    """Turn one detected event into queued runs, at most once."""

    def __init__(self, store, registry, *, enqueue=None, on_event=None):
        self.store = store
        self.registry = registry
        self.enqueue = enqueue
        self.on_event = on_event or (lambda event: None)

    def dispatch(self, event: dict) -> dict:
        """Save the event, queue the workflows that want it, and report what happened."""
        if not isinstance(event, dict):
            return {"accepted": False, "reason": "The event is not a record."}
        source = str(event.get("source") or "event")
        payload = event.get("payload")
        payload = dict(payload) if isinstance(payload, dict) else {}
        key = event_key(event)
        event_id = self.store.record_event(key, source=source, payload=payload,
                                           note=str(event.get("note") or ""))
        if event_id is None:
            self.on_event({"event": "duplicate", "source": source, "key": key})
            return {"accepted": False, "reason": DUPLICATE, "key": key,
                    "runs": [], "matched": 0}
        subs = self._matches(event, source)
        if not subs:
            self.store.finish_event(event_id, UNMATCHED,
                                    note="No active workflow listens to this event.")
            self.on_event({"event": "unmatched", "source": source, "event_id": event_id})
            return {"accepted": True, "reason": UNMATCHED, "event_id": event_id,
                    "key": key, "runs": [], "matched": 0, "subs": []}
        initial = dict(payload)
        initial.setdefault("trigger", trigger_meta(event, event_id, source))
        runs, problems, used = [], [], []
        for sub in subs:
            if not sub.get("active"):
                continue
            flow = self.registry.flow(sub["flow_id"])
            if flow is None:
                problems.append(f"{sub['flow_name']}: the workflow file is gone.")
                continue
            try:
                run_id = self._queue(flow, sub, initial, event_id)
            except Exception as exc:         # noqa: BLE001 - saved on the event
                problems.append(f"{sub['flow_name']}: {exc}")
                continue
            runs.append({"run_id": run_id, "flow_id": sub["flow_id"],
                         "flow": sub["flow_name"], "node_id": sub["node_id"]})
            used.append(sub)
        if not runs:
            note = " ".join(problems) or "The workflows that listen are paused."
            self.store.finish_event(event_id, UNMATCHED, note=note)
            self.on_event({"event": "unmatched", "source": source, "event_id": event_id})
            return {"accepted": True, "reason": UNMATCHED, "event_id": event_id,
                    "key": key, "runs": [], "matched": 0,
                    "problems": problems, "subs": used}
        first = used[0]
        status = FAILED if problems and not runs else QUEUED
        self.store.finish_event(event_id, QUEUED if not problems else "partial",
                                flow_id=first["flow_id"], node_id=first["node_id"],
                                note=" ".join(problems))
        self.on_event({"event": "queued", "source": source, "event_id": event_id,
                       "runs": runs, "status": status})
        return {"accepted": True, "reason": QUEUED, "event_id": event_id, "key": key,
                "runs": runs, "matched": len(runs), "problems": problems, "subs": used}

    # -- matching --------------------------------------------------------
    def _matches(self, event: dict, source: str) -> list[dict]:
        """The active subscriptions this event belongs to."""
        if source == "webhook":
            return self.registry.webhook_for(str(event.get("path") or ""),
                                             str(event.get("method") or "POST"))
        if source == "email":
            return [sub for sub in self.registry.email()
                    if mail_matches(sub.get("config") or {}, event)]
        if source == "database":
            out = []
            for sub in self.registry.database():
                config = sub.get("config") or {}
                table = str(event.get("table") or "")
                wanted = str(config.get("table") or "").strip()
                if wanted and table and wanted.lower() != table.lower():
                    continue
                out.append(sub)
            return out
        if source == "file":
            out = []
            folder = str(event.get("folder") or "").rstrip("/\\").lower()
            for sub in self.registry.files():
                watched = str((sub.get("config") or {}).get("folder") or "").rstrip("/\\").lower()
                if not watched or not folder or watched == folder:
                    out.append(sub)
            return out
        if source == "schedule":
            return self.registry.schedule()
        return []

    def _queue(self, flow: dict, sub: dict, initial: dict, event_id: str) -> str:
        if self.enqueue is None:
            raise RuntimeError("No execution queue is connected.")
        return self.enqueue(flow, sub, initial, event_id)


def mail_matches(config: dict, event: dict) -> bool:
    """True when an email matches a trigger's filters."""
    sender = str(event.get("sender") or "").lower()
    subject = str(event.get("subject") or "").lower()
    wanted_from = str(config.get("from_contains") or "").strip().lower()
    if wanted_from and wanted_from not in sender:
        return False
    wanted_subject = str(config.get("subject_contains") or "").strip().lower()
    if wanted_subject and wanted_subject not in subject:
        return False
    if config.get("has_attachment") and not event.get("attachments"):
        return False
    folder = str(config.get("folder") or "").strip()
    got = str(event.get("folder") or "").strip()
    if folder and got and folder.lower() != got.lower():
        return False
    return True


__all__ = ["EventDispatcher", "event_key", "trigger_meta", "mail_matches",
           "DUPLICATE", "UNMATCHED", "QUEUED", "FAILED"]
