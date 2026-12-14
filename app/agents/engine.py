"""The agent engine: routes a verified message to the sender's agent and runs
that agent's workflow, pausing at approval steps until the approver replies.
"""
from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .intents import (APPROVE_WORDS, Intent, find_dates, parse_amount, parse_decision,
                      parse_intent, parse_leave_dates, request_code, working_days)
from .store import OrgStore
from .workflows import when_matches

CONVERSATION_TTL = timedelta(minutes=30)
MAX_ATTACHMENTS, MAX_ATTACHMENT_BYTES = 5, 10 * 1024 * 1024
STOPWORDS = {"the", "our", "my", "to", "please", "mr", "mrs", "ms", "dr", "team", "dept",
             "department", "office", "a", "an", "of", "and"}
HELP = ("I can help with:\n- Leave: \"I need leave from 12 Dec to 15 Dec\"\n"
        "- Forwarding: \"Tell Mary the meeting moved to 3pm\"\n"
        "- Approvals: \"Please approve the attached contract\" or \"Approve invoice MWK 250,000\"\n"
        "- \"leave balance\", \"status\", \"cancel LV-12\"\n"
        "When I ask you to approve something, reply APPROVE or REJECT with the code.")


@dataclass
class Inbound:
    channel: str                       # "email" | "whatsapp"
    sender: str                        # verified address / phone
    text: str
    subject: str = ""
    quoted: str = ""                   # quoted/forwarded text below the reply
    external_id: str = ""
    attachments: list[tuple[str, bytes]] = field(default_factory=list)


def _fill(template: str, values: dict[str, Any]) -> str:
    """{name} substitution only: no attribute access or format specs."""
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), "")), template)


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name)[:80] or "file"


class Engine:
    def __init__(self, store: OrgStore,
                 classifier: Callable[[str], Intent | None] | None = None):
        self.store = store
        self.classifier = classifier
        self.calendar = None            # (employee_id, text) -> reply
        self._lock = threading.RLock()

    # ================================================================ public API
    def handle_inbound(self, msg: Inbound) -> None:
        with self._lock:
            if msg.external_id and not self.store.mark_seen(msg.channel, msg.external_id):
                return
            sender = self.store.find_by_channel(msg.channel, msg.sender)
            if sender is None:  # never reply to strangers: avoids spam and backscatter
                self.store.audit("system", "unknown_sender", detail=f"{msg.channel}:{msg.sender}")
                return
            agent = self.store.agent_for(sender["id"])
            if agent is None or not agent["enabled"]:
                # The address belongs to no employee with an agent: stay silent.
                self.store.audit("system", "no_agent_for_sender",
                                 detail=f"{msg.channel}:{msg.sender}")
                return
            try:
                self._handle(sender, agent, msg)
            except Exception as exc:  # keep the service alive; tell the person plainly
                self.store.audit("system", "engine_error", detail=repr(exc))
                self._reply(msg, "Sorry, something went wrong on my side. Your admin has been "
                                 "notified in the audit log; please try again shortly.")

    def decide(self, request_id: int, approved: bool, comment: str = "",
               approver_id: str | None = None) -> str:
        """Record a decision. ``approver_id=None`` means an administrator override."""
        with self._lock:
            req = self.store.get_request(request_id)
            if not req or req["status"] != "pending":
                return "That request is no longer waiting for a decision."
            if approver_id is not None and req["approver_id"] != approver_id:
                return "That request isn't waiting for your decision."
            actor = approver_id or "admin"
            return self._apply_decision(req, approved, comment, actor)

    def cancel(self, request_id: int, requester_id: str | None = None) -> str:
        with self._lock:
            req = self.store.get_request(request_id)
            if not req or req["status"] not in ("pending", "collecting", "stalled"):
                return "That request can't be cancelled."
            if requester_id is not None and req["requester_id"] != requester_id:
                return "You can only cancel your own requests."
            self._finish(req, "cancelled", notify=False)
            self.store.audit(requester_id or "admin", "cancelled", req["id"])
            return f"{request_code(req['kind'], req['id'])} cancelled."

    def retry_stalled(self, request_id: int) -> str:
        """After the admin fixes the org chart, resume a request that had no approver."""
        with self._lock:
            req = self.store.get_request(request_id)
            if not req or req["status"] != "stalled":
                return "That request isn't stalled."
            req["status"] = "pending"
            self._advance(req)
            return "Resumed."

    def expire_stale(self) -> int:
        """Cancel requests still waiting for information after the conversation expired."""
        with self._lock:
            count = 0
            for req in self.store.list_requests("collecting"):
                conv = self.store.get_conversation(req["requester_id"])
                if conv is None or self._stale(conv):
                    self._finish(req, "cancelled", notify=False)
                    self.store.set_conversation(req["requester_id"], None)
                    count += 1
            return count

    # ================================================================ message handling
    def _handle(self, sender: dict[str, Any], agent: dict[str, Any], msg: Inbound) -> None:
        text = msg.text.strip()
        from ..services.doc_calendar import TRIGGER
        if self.calendar is not None and TRIGGER.search(text):
            self._reply(msg, self.calendar(sender["id"], text))
            return
        pending = self.store.list_requests("pending", approver_id=sender["id"])
        decision = parse_decision(text)
        if decision and (pending or decision["request_id"]):
            self._handle_decision(sender, msg, decision, pending)
            return

        conv = self.store.get_conversation(sender["id"])
        if conv and self._stale(conv):
            self.store.set_conversation(sender["id"], None)
            conv = None
        if conv and self._continue(sender, agent, msg, conv):
            return

        today = self.store.now().date()
        intent = parse_intent(text, today, bool(msg.attachments), self._holidays())
        if intent.name == "unknown":
            intent = self._custom_intent(agent, text) or (
                self.classifier(text) if self.classifier else None) or intent
        if intent.name == "help":
            self._reply(msg, HELP)
        elif intent.name == "unknown":
            # The subject may name the work: the workflow's keywords decide.
            wf = self._responsible_workflow(agent, intent, msg)
            if wf is not None and wf.get("intent") == "custom":
                self._start(sender, agent, msg, Intent("custom", {
                    "workflow_id": wf["id"], "title": text.splitlines()[0][:120] or msg.subject[:120]}))
            else:
                # No workflow owns these words: only record them, do not act.
                self.store.audit(sender["name"], "no_workflow", detail=text[:120])
        elif intent.name == "balance":
            self._reply(msg, self._balance_text(sender))
        elif intent.name == "status":
            self._reply(msg, self._status_text(sender))
        elif intent.name == "cancel":
            self._reply(msg, self._cancel_text(sender, intent.data.get("request_id")))
        else:
            self._start(sender, agent, msg, intent)

    # ---- decisions
    def _handle_decision(self, sender, msg, decision, pending) -> None:
        wanted = decision["request_id"]
        if wanted:
            req = self.store.get_request(wanted)
            if not req or req["status"] != "pending" or req["approver_id"] != sender["id"]:
                self._reply(msg, f"I can't find a request {wanted} waiting for your decision.")
                return
        elif len(pending) == 1:
            req = pending[0]
        else:
            lines = "\n".join(f"- {request_code(r['kind'], r['id'])}: {self._summary(r)}"
                              for r in pending)
            self._reply(msg, "You have several requests waiting. Reply with the code, e.g. "
                             f"APPROVE {request_code(pending[0]['kind'], pending[0]['id'])}:\n{lines}")
            return
        result = self._apply_decision(req, decision["approve"], decision["comment"], sender["id"])
        self._reply(msg, result)

    def _apply_decision(self, req, approved: bool, comment: str, actor: str) -> str:
        code = request_code(req["kind"], req["id"])
        req["trail"].append({"step": req["step_index"], "approver_id": req["approver_id"],
                             "by": actor, "approved": approved, "comment": comment,
                             "at": self.store.stamp()})
        self.store.audit(actor, "approved" if approved else "rejected", req["id"], comment)
        if approved:
            req["status"], req["approver_id"] = "pending", None
            req["step_index"] += 1
            self._advance(req)
            return f"Thanks, {code} approved."
        who = self._person_name(actor)
        note = f"{code} was rejected by {who}." + (f" Reason: {comment}" if comment else "")
        self._finish(req, "rejected", note=note)
        return f"{code} rejected. I've told the requester."

    # ---- multi-turn follow-ups
    def _stale(self, conv: dict[str, Any]) -> bool:
        return self.store.now() - datetime.fromisoformat(conv["_updated"]) > CONVERSATION_TTL

    def _continue(self, sender, agent, msg, conv) -> bool:
        req = self.store.get_request(conv["request_id"])
        if not req or req["status"] != "collecting":
            self.store.set_conversation(sender["id"], None)
            return False
        text = msg.text.strip()
        if re.match(r"^\s*cancel\b", text, re.I):
            self._finish(req, "cancelled", notify=False)
            self.store.set_conversation(sender["id"], None)
            self._reply(msg, "Okay, cancelled.")
            return True
        payload = req["payload"]
        asking = conv["asking"]
        if asking == "choose_target":
            picked = self._pick_candidate(conv["candidates"], text)
            if picked is None:
                self._reply(msg, "Please reply with the number or full name from the list.")
                return True
            payload["target_id"] = picked
        elif asking == "dates":
            dates = parse_leave_dates(text, self.store.now().date(), self._holidays())
            if not dates:
                self._reply(msg, "I couldn't read dates from that. Try \"12 Dec to 15 Dec\" or "
                                 "\"21 Dec for 3 days\".")
                return True
            self._set_dates(payload, *dates)
        elif asking == "amount":
            amount = parse_amount(text)
            if not amount:
                self._reply(msg, "Please include the currency, e.g. MWK 250,000 or $1,200.")
                return True
            payload["amount"], payload["currency"] = amount
        elif asking in ("title", "message"):
            payload[asking] = text[:2000]
        elif asking == "target":
            payload["target_text"] = text
        req["payload"] = payload
        self._save_attachments(req, msg)
        self.store.set_conversation(sender["id"], None)
        self.store.save_request(req)
        self._advance(req)
        return True

    @staticmethod
    def _pick_candidate(candidates: list[dict[str, str]], text: str) -> str | None:
        text = text.strip().lower()
        if text.isdigit() and 1 <= int(text) <= len(candidates):
            return candidates[int(text) - 1]["id"]
        hits = [c["id"] for c in candidates if text and text in c["name"].lower()]
        return hits[0] if len(hits) == 1 else None

    # ---- starting a workflow
    def _custom_intent(self, agent, text: str) -> Intent | None:
        low = text.lower()
        for wf in agent["workflows"]:
            if wf["enabled"] and wf["intent"] == "custom" and any(k in low for k in wf["keywords"]):
                return Intent("custom", {"workflow_id": wf["id"], "title": text.splitlines()[0][:120]})
        return None

    def _responsible_workflow(self, agent, intent: Intent, msg: Inbound) -> dict | None:
        """The enabled workflow of this agent that owns the message, or None.

        The intent comes first. Then the workflow's own keywords and name are checked
        against the subject and the body, so a custom workflow can claim its work.
        """
        enabled = [w for w in agent.get("workflows") or [] if w.get("enabled")]
        for wf in enabled:
            if wf.get("intent") == intent.name and (
                    intent.name != "custom" or wf.get("id") == intent.data.get("workflow_id")):
                return wf
        words = f"{msg.subject} {msg.text}".lower()
        for wf in enabled:
            names = [str(k).lower() for k in wf.get("keywords") or []]
            names.append(str(wf.get("name") or "").lower())
            if any(name and name in words for name in names):
                return wf
        return None

    def _start(self, sender, agent, msg, intent: Intent) -> None:
        wf = self._responsible_workflow(agent, intent, msg)
        if wf is None:
            # No workflow is responsible for this message: do not act.
            self.store.audit(sender["name"], "no_workflow", detail=(msg.subject or msg.text)[:120])
            return
        kind = {"leave_request": "leave", "forward_message": "forward",
                "document_approval": "document", "transaction_approval": "transaction"}.get(
                    intent.name, "custom")
        payload = dict(intent.data)
        payload.pop("workflow_id", None)
        payload["source_channel"] = msg.channel
        payload["subject"] = msg.subject
        if intent.name == "forward_message" and not payload.get("message"):
            payload["message"] = msg.quoted.strip()[:2000]
        if intent.name in ("document_approval", "custom") and msg.subject and not payload.get("title"):
            payload["title"] = msg.subject[:120]
        req_id = self.store.create_request(kind, sender["id"], agent["id"], wf["id"], payload)
        req = self.store.get_request(req_id)
        self._save_attachments(req, msg)
        if intent.name == "document_approval" and req["payload"].get("attachments"):
            names = ", ".join(a["name"] for a in req["payload"]["attachments"])
            req["payload"]["title"] = msg.subject or names
        self.store.save_request(req)
        self.store.audit(sender["name"], "request_started", req_id, f"{wf['id']} via {msg.channel}")
        self._advance(req)

    def _save_attachments(self, req, msg: Inbound) -> None:
        if not msg.attachments:
            return
        saved = req["payload"].setdefault("attachments", [])
        folder = self.store.attachments_dir / str(req["id"])
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in msg.attachments:
            if len(saved) >= MAX_ATTACHMENTS or len(data) > MAX_ATTACHMENT_BYTES:
                self.store.audit("system", "attachment_skipped", req["id"], name)
                continue
            path = folder / f"{uuid.uuid4().hex[:6]}_{_safe_name(name)}"
            path.write_bytes(data)
            saved.append({"name": _safe_name(name), "path": str(path)})

    # ================================================================ workflow runner
    def _advance(self, req) -> None:
        wf = self._workflow_of(req)
        if wf is None:
            self._finish(req, "stalled", note="The workflow for this request was removed or disabled.")
            return
        steps, payload = wf["steps"], req["payload"]
        requester = self.store.get_employee(req["requester_id"])
        i = req["step_index"]
        while i < len(steps):
            step, kind = steps[i], steps[i]["type"]
            req["step_index"] = i
            if kind == "collect":
                question = self._missing(req, requester, step["fields"])
                if question:
                    req["status"] = "collecting"
                    self.store.save_request(req)
                    self.store.set_conversation(requester["id"], {"request_id": req["id"], **question["state"]})
                    self._to_requester(req, question["ask"])
                    return
            elif kind == "check_balance":
                problem = self._balance_problem(req, requester)
                if problem:
                    self._finish(req, "rejected", note=f"{request_code(req['kind'], req['id'])} can't go ahead: {problem}")
                    return
            elif kind == "approve":
                if when_matches(step.get("when"), payload):
                    approver = self._resolve(step["approver"], requester, req)
                    if approver is None and step["if_none"] == "stall":
                        self._finish(req, "stalled", note=f"{request_code(req['kind'], req['id'])} is waiting: I "
                                     f"couldn't find who should approve it ({step['approver']}). "
                                     "Your administrator has been flagged.")
                        self.store.audit("system", "no_approver", req["id"], step["approver"])
                        return
                    if approver is not None:
                        req["status"], req["approver_id"] = "pending", approver["id"]
                        self.store.save_request(req)
                        self._ask_approval(req, requester, approver)
                        return
            elif kind == "notify":
                for person in self._targets(step["to"], requester, req):
                    self._tell(person, self._text(step["text"], req, requester), req)
            elif kind == "forward":
                if not self._forward(req, requester, step["to"]):
                    return
            elif kind == "record" and step["action"] == "deduct_leave":
                problem = self._balance_problem(req, requester)
                if problem:
                    self._finish(req, "rejected", note=f"{request_code(req['kind'], req['id'])} can't be "
                                 f"recorded: {problem}")
                    return
                self.store.record_leave(req["id"], requester["id"], payload["leave_type"],
                                        payload["start"], payload["end"], payload["days"])
            elif kind == "record":
                self.store.audit("system", "record", req["id"], self._summary(req))
            i += 1
        req["step_index"] = len(steps)
        self._finish(req, "approved", notify=False)

    def _workflow_of(self, req):
        agent = self.store.get_agent(req["agent_id"]) if req["agent_id"] else None
        return next((w for w in agent["workflows"] if w["id"] == req["workflow_id"]), None) if agent else None

    # ---- collect
    def _missing(self, req, requester, fields: list[str]) -> dict[str, Any] | None:
        p = req["payload"]
        for name in fields:
            if name == "dates" and not (p.get("start") and p.get("end")):
                return {"ask": "Which dates do you need? For example \"12 Dec to 15 Dec\" or "
                               "\"21 Dec for 3 days\".", "state": {"asking": "dates"}}
            if name == "amount" and not p.get("amount"):
                return {"ask": "What's the amount, with currency? For example MWK 250,000 or $1,200.",
                        "state": {"asking": "amount"}}
            if name == "title" and not p.get("title"):
                return {"ask": "What is this document called, or what is it about?",
                        "state": {"asking": "title"}}
            if name == "message" and not p.get("message"):
                return {"ask": "What should the message say?", "state": {"asking": "message"}}
            if name == "target" and not p.get("target_id"):
                if not p.get("target_text"):
                    return {"ask": "Who should I send it to?", "state": {"asking": "target"}}
                matches, used = self._match_people(p["target_text"], p.get("message", ""), requester)
                if len(matches) == 1:
                    p["target_id"] = matches[0]["id"]
                    if used:
                        p["message"] = " ".join(p.get("message", "").split()[used:])
                    continue
                p.pop("target_text", None)
                if not matches:
                    return {"ask": "I couldn't find that person in the staff directory. Who should I "
                                   "send it to? (full name, position or department)",
                            "state": {"asking": "target"}}
                listing = "\n".join(f"{n}. {m['name']} ({m['position']})" for n, m in enumerate(matches, 1))
                return {"ask": f"Which one did you mean?\n{listing}",
                        "state": {"asking": "choose_target",
                                  "candidates": [{"id": m["id"], "name": m["name"]} for m in matches]}}
        if "dates" in fields and p.get("start") and not p.get("days"):
            p["days"] = working_days(date.fromisoformat(p["start"]), date.fromisoformat(p["end"]),
                                     self._holidays())
        return None

    def _set_dates(self, payload, start: date, end: date) -> None:
        payload.update(start=start.isoformat(), end=end.isoformat(),
                       days=working_days(start, end, self._holidays()))

    def _match_people(self, target_text: str, message: str, requester) -> tuple[list[dict], int]:
        """Find staff named by the sender.

        Returns (matches, message_words_used). "tell John Banda the..." splits the
        name across target and message, so extra leading message words are tried.
        """
        staff = [e for e in self.store.list_employees() if e["id"] != requester["id"]]
        words = lambda text: re.findall(r"[a-z0-9]+", text.lower())  # noqa: E731
        extra = message.split()
        fallback: tuple[list[dict], int] = ([], 0)
        for used in (0, 1, 2):
            tokens = [t for t in words(" ".join([target_text, *extra[:used]])) if t not in STOPWORDS]
            if not tokens:
                continue
            if tokens in (["manager"], ["boss"], ["supervisor"]):
                boss = self.store.manager_of(requester)
                return ([boss] if boss else []), 0
            exact = [e for e in staff if words(e["name"]) == tokens]
            if len(exact) == 1:
                return exact, used
            named = [e for e in staff if all(t in words(e["name"]) for t in tokens)]
            if len(named) == 1:
                person = named[0]
                rest = [w for w in words(person["name"]) if w not in tokens]
                while used < len(extra) and extra[used].lower().strip(",.:") in rest:
                    rest.remove(extra[used].lower().strip(",.:"))
                    used += 1
                return named, used
            if named and not fallback[0]:
                fallback = (named, 0)  # ambiguous: a later word may narrow it
                continue
            if not named:
                by_role = [e for e in staff if query_hit(tokens, e["position"])
                           or query_hit(tokens, e["department"])]
                if by_role:
                    return by_role, used
        return fallback


    # ---- leave checks
    def _balance_problem(self, req, requester) -> str | None:
        p = req["payload"]
        start, end = date.fromisoformat(p["start"]), date.fromisoformat(p["end"])
        if start < self.store.now().date():
            return "those dates are in the past."
        if p.get("days", 0) <= 0:
            return "those dates contain no working days."
        clash = self.store.leave_overlapping(requester["id"], p["start"], p["end"])
        if clash:
            return f"you already have leave booked {clash['start']} to {clash['end']}."
        left = self.store.balance(requester["id"], p["leave_type"])
        if left is not None and p["days"] > left:
            return (f"you asked for {p['days']:g} working day(s) of {p['leave_type']} leave but only "
                    f"{left:g} remain.")
        return None

    # ---- people resolution
    def _resolve(self, spec: str, requester, req) -> dict[str, Any] | None:
        today = self.store.now().date().isoformat()
        if spec == "requester":
            return requester
        if spec.startswith("employee:"):
            return self.store.get_employee(spec.split(":", 1)[1])
        if spec == "top":
            chain = self.store.chain_up(requester)
            return self._available(chain[-1], today, requester) if chain else None
        if spec.startswith("manager:"):
            chain = self.store.chain_up(requester)
            level = int(spec.split(":")[1])
            return self._available(chain[level - 1], today, requester) if len(chain) >= level else None
        if spec.startswith("role:"):
            people = self._role_holders(spec[5:], requester)
            for person in people:
                if not self.store.on_leave(person["id"], today):
                    return person
            return people[0] if people else None
        return None

    def _role_holders(self, role: str, requester) -> list[dict[str, Any]]:
        """Staff whose position or department equals ``role``: exact position first,
        then the most senior (closest to the top of the reporting line), then by name."""
        wanted = role.strip().lower()
        holders = [e for e in self.store.list_employees() if e["id"] != requester["id"]
                   and wanted in (e["position"].lower(), e["department"].lower())]
        return sorted(holders, key=lambda e: (e["position"].lower() != wanted,
                                              len(self.store.chain_up(e)), e["name"].lower()))

    def _available(self, person, today: str, requester):
        """Skip approvers who are on approved leave today by escalating to their manager."""
        seen = {requester["id"]}
        while person and person["id"] not in seen:
            if not self.store.on_leave(person["id"], today):
                return person
            seen.add(person["id"])
            person = self.store.manager_of(person)
        return None

    def _targets(self, spec: str, requester, req) -> list[dict[str, Any]]:
        if spec == "payload_target":
            person = self.store.get_employee(req["payload"].get("target_id"))
            return [person] if person else []
        if spec.startswith("role:"):
            return self._role_holders(spec[5:], requester)
        person = self._resolve(spec, requester, req)
        return [person] if person else []

    # ---- delivering
    def _forward(self, req, requester, spec: str) -> bool:
        targets = self._targets(spec, requester, req)
        if not targets:
            self._finish(req, "stalled", note="I couldn't work out who to forward that to.")
            return False
        p = req["payload"]
        body = (f"Message from {requester['name']} ({requester['position']}):\n\n{p.get('message', '')}")
        files = [a["path"] for a in p.get("attachments", [])]
        for person in targets:
            self._tell(person, body, req, subject=f"Message from {requester['name']}", attachments=files)
            p["target"] = person["name"]
        self.store.audit(requester["name"], "forwarded", req["id"], ", ".join(t["name"] for t in targets))
        return True

    def _ask_approval(self, req, requester, approver) -> None:
        code = request_code(req["kind"], req["id"])
        files = [a["path"] for a in req["payload"].get("attachments", [])]
        if approver["id"] == requester["id"]:
            ask = f"Please confirm {code}: {self._summary(req)}\nReply APPROVE {code} or REJECT {code}."
        else:
            ask = (f"Approval needed ({code}) from {requester['name']}, {requester['position']}:\n"
                   f"{self._summary(req)}\n\nReply APPROVE {code} or REJECT {code} <reason>.")
        self._tell(approver, ask, req, subject=f"Approval needed: {code}", attachments=files)
        if approver["id"] != requester["id"]:
            self._to_requester(req, f"{code} sent to {approver['name']} for approval. "
                                    "I'll tell you as soon as they decide.")

    def _finish(self, req, status: str, note: str = "", notify: bool = True) -> None:
        req["status"], req["approver_id"] = status, None
        self.store.save_request(req)
        self.store.set_conversation(req["requester_id"], None) if status != "collecting" else None
        if note and notify:
            self._to_requester(req, note)
        if status in ("approved", "rejected", "stalled"):
            self.store.audit("system", f"request_{status}", req["id"], note or self._summary(req))

    def _to_requester(self, req, text: str) -> None:
        person = self.store.get_employee(req["requester_id"])
        if person:
            self._tell(person, text, req)

    def _text(self, template: str, req, requester) -> str:
        p = req["payload"]
        return _fill(template, {**p, "requester": requester["name"], "id": req["id"],
                                "code": request_code(req["kind"], req["id"]),
                                "kind": req["kind"], "status": req["status"],
                                "summary": self._summary(req)})

    def _tell(self, person, body: str, req, subject: str = "", attachments=None) -> None:
        """Queue a message on the person's preferred channel(s)."""
        sent = False
        for channel in ("email", "whatsapp"):
            if person["channel"] not in (channel, "both"):
                continue
            address = person["email"] if channel == "email" else person["phone"]
            if not address:
                continue
            self.store.enqueue(person["id"], channel, address, body,
                               subject or f"{request_code(req['kind'], req['id'])}",
                               attachments if channel == "email" else [], req["id"])
            sent = True
        if not sent:
            self.store.audit("system", "undeliverable", req["id"], person["name"])

    def _reply(self, msg: Inbound, text: str) -> None:
        subject = "Re: " + msg.subject if msg.subject else "Your assistant"
        self.store.enqueue(None, msg.channel, msg.sender, text, subject)

    # ---- summaries and read-only answers
    def _summary(self, req) -> str:
        p, kind = req["payload"], req["kind"]
        if kind == "leave":
            span = p["start"] if p["start"] == p["end"] else f"{p['start']} to {p['end']}"
            return f"{p.get('leave_type', 'annual')} leave, {span} ({p.get('days', 0):g} working day(s))"
        if kind == "transaction":
            amount = f"{p['currency']} {p['amount']:,.2f}" if p.get("amount") else "amount not given"
            return f"{p.get('title', 'Transaction')} - {amount}"
        if kind == "document":
            return f"{p.get('title', 'Document')}" + (
                f" ({len(p['attachments'])} file(s) attached)" if p.get("attachments") else "")
        if kind == "forward":
            return f"message to {p.get('target', p.get('target_text', '?'))}"
        return p.get("title", "Request")

    def _balance_text(self, emp) -> str:
        bal = self.store.balances(emp["id"])
        if not bal:
            return "No leave balance is recorded for you yet."
        return "Your leave balance:\n" + "\n".join(f"- {k}: {v:g} day(s)" for k, v in sorted(bal.items()))

    def _status_text(self, emp) -> str:
        mine = [r for r in self.store.list_requests(requester_id=emp["id"], limit=8)]
        waiting = self.store.list_requests("pending", approver_id=emp["id"])
        lines = [f"- {request_code(r['kind'], r['id'])} [{r['status']}]: {self._summary(r)}" for r in mine]
        text = "Your recent requests:\n" + "\n".join(lines) if lines else "You have no requests yet."
        if waiting:
            text += "\n\nWaiting for your decision:\n" + "\n".join(
                f"- {request_code(r['kind'], r['id'])}: {self._summary(r)}" for r in waiting)
        return text

    def _cancel_text(self, emp, request_id: int | None) -> str:
        if request_id is None:
            open_ = [r for r in self.store.list_requests(requester_id=emp["id"])
                     if r["status"] in ("pending", "collecting", "stalled")]
            if len(open_) != 1:
                return "Tell me which one: CANCEL followed by the code, e.g. CANCEL LV-12."
            request_id = open_[0]["id"]
        return self.cancel(request_id, emp["id"])

    def _person_name(self, actor: str) -> str:
        person = self.store.get_employee(actor)
        return person["name"] if person else "an administrator"

    def _holidays(self) -> set[date]:
        out = set()
        for token in self.store.get_setting("holidays").replace("\n", ",").split(","):
            try:
                out.add(date.fromisoformat(token.strip()))
            except ValueError:
                pass
        return out


def query_hit(tokens: list[str], field_value: str) -> bool:
    words = set(re.findall(r"[a-z0-9]+", (field_value or "").lower()))
    return bool(words) and all(t in words for t in tokens)
