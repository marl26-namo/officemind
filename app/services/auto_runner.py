"""Runs workflows at the times their schedule trigger sets.

The desktop app ticks this runner. Each tick:

1. expires approval requests that ran out of time;
2. reads the mailbox, so a person can answer an approval with ``APPROVE ap_xxx`` or
   ``REJECT ap_xxx`` from email or WhatsApp;
3. starts every workflow whose schedule is due this minute, once, as a **live** run.

A live run uses the real mailbox, the real documents folder, the real staff records and
the AI tools, so a scheduled email goes out with the document the run made.

The state (which minute already ran) is kept in ``settings/auto_runs.json`` inside the
project, so a restart does not run the same minute twice.

Plain Python, no Qt.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import run_schedule
from .approvals import APPROVED, REJECTED, ApprovalStore, send_decision_email
from .connections import ConnectionStore
from .executor import Executor
from .integrations import IntegrationStore, WorkspaceJson
from .runs import RunStore

STATE_FILE = "settings/auto_runs.json"
_DECISION = re.compile(r"^\s*(approve|approved|reject|rejected|decline)\b[\s:#-]*(ap_[0-9a-f]+)",
                       re.I)


def parse_approval_reply(subject: str, text: str) -> tuple[str, bool] | None:
    """``(approval id, approved)`` from a reply, or ``None`` when it is not a decision."""
    body = f"{text or ''}\n{subject or ''}".strip()
    for line in body.splitlines():
        found = _DECISION.match(line.strip())
        if found:
            return found.group(2).lower(), found.group(1).lower() in (
                "approve", "approved")
    return None


class AutoRunner:
    """Checks the clock, the inbox and the approvals, and starts the due workflows."""

    def __init__(self, workspace, *, mail=None, agent_runner=None, approvals=None,
                 runs=None, on_note=None, now=None, mail_send=None, mail_fetch=None,
                 manager=None):
        self.workspace = workspace
        # When a Phase 5 manager is given, a due schedule is queued for a worker
        # instead of running on this thread.
        self.manager = manager
        self.mail = mail
        self.agent_runner = agent_runner
        self.mail_send = mail_send
        self.mail_fetch = mail_fetch
        self.approvals = approvals or (ApprovalStore(workspace) if workspace is not None else None)
        self.runs = runs or (RunStore(workspace) if workspace is not None else None)
        self.on_note = on_note or (lambda text: None)
        self._clock = now
        self._state: dict | None = None

    # -- state -----------------------------------------------------------
    def _load_state(self) -> dict:
        if self._state is not None:
            return self._state
        state = {}
        if self.workspace is not None:
            try:
                state = self.workspace.read_json(STATE_FILE, {}) or {}
            except Exception:                 # a damaged file must not stop the clock
                state = {}
        self._state = state if isinstance(state, dict) else {}
        self._state.setdefault("last", {})
        return self._state

    def _save_state(self) -> None:
        if self.workspace is not None and self._state is not None:
            self.workspace.write_json(STATE_FILE, self._state)

    # -- workflows -------------------------------------------------------
    def workflows(self) -> list[dict]:
        if self.workspace is None:
            return []
        out = []
        for stem in self.workspace.flow_stems():
            try:
                flow = self.workspace.load_flow(stem)
            except Exception:                 # one bad file must not stop the others
                continue
            if isinstance(flow, dict) and self.schedule_nodes(flow):
                out.append(flow)
        return out

    @staticmethod
    def schedule_nodes(flow: dict) -> list[dict]:
        return [n for n in flow.get("nodes") or [] if n.get("type") == "schedule"]

    def due(self, now: datetime | None = None) -> list[tuple[dict, dict]]:
        """The (flow, schedule node) pairs due this minute and not yet run.

        A paused, draft or failed workflow keeps its times but is not started.
        """
        moment = now or self._clock or datetime.now()
        state = self._load_state()
        out = []
        for flow in self.workflows():
            if str(flow.get("status") or "active").strip().lower() not in (
                    "active", "running"):
                continue
            for node in self.schedule_nodes(flow):
                config = node.get("config") or {}
                if not run_schedule.is_due(config, moment):
                    continue
                key = run_schedule.due_key(flow.get("id", ""), node.get("id", ""), moment)
                if key in state["last"]:
                    continue
                out.append((flow, node))
        return out

    def tick(self, now: datetime | None = None) -> dict:
        """One clock tick: approvals, inbox replies, then the due workflows."""
        moment = now or self._clock or datetime.now()
        result = {"ran": [], "errors": [], "notes": []}
        if self.workspace is None:
            return result
        if self.approvals is not None:
            try:
                # Before the timeout check, so an answer given in time still counts.
                from . import approval_online
                for record in approval_online.pull(self.approvals):
                    result["notes"].append(
                        f"Approval {record['id']} answered online: {record['status']}.")
            except Exception as exc:          # noqa: BLE001
                result["errors"].append(f"Online approvals: {exc}")
            try:
                for changed in self.approvals.expire_due(moment):
                    result["notes"].append(f"Approval {changed['id']} is now {changed['status']}.")
            except Exception as exc:          # noqa: BLE001 - keep the clock running
                result["errors"].append(f"Approvals: {exc}")
        try:
            self.check_approval_replies(result)
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Inbox: {exc}")
        try:
            # A decision made in the shared approvals table counts too.
            if self.approvals is not None:
                for record in self.approvals.pull_decisions():
                    result["notes"].append(
                        f"Approval {record['id']} {record['status']} from the approvals table.")
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Approvals table: {exc}")
        try:
            self.notify_decisions(result)
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Decision email: {exc}")
        try:
            # In order: the person before answered, so the next person gets the email.
            self.notify_next_approver(result)
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Next approver: {exc}")
        try:
            # A decision (by reply, by the inbox or by the timeout) sends the work on
            # to the next step, for example the email to the director.
            self.resume_decided(result)
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Approval follow-up: {exc}")
        try:
            from . import doc_calendar
            result["notes"] += doc_calendar.run_due(self.workspace, self._make_document,
                                                    moment.date())
        except Exception as exc:              # noqa: BLE001
            result["errors"].append(f"Document calendar: {exc}")
        state = self._load_state()
        for flow, node in self.due(moment):
            key = run_schedule.due_key(flow.get("id", ""), node.get("id", ""), moment)
            state["last"][key] = moment.isoformat(timespec="seconds")
            self._save_state()                # before the run, so a slow run never repeats
            if self.manager is not None:
                run_id = self.manager.schedule(flow, str(node.get("id") or ""), moment)
                if run_id:
                    result["ran"].append({"flow": flow.get("name", ""),
                                          "status": "queued", "run_id": run_id})
                continue
            outcome = self._run(flow)
            result["ran"].append({"flow": flow.get("name", ""), "status": outcome["status"]})
            if outcome["status"] == "error":
                result["errors"].append(f"{flow.get('name', 'Workflow')}: {outcome.get('error', '')}")
        for text in result["notes"]:
            self.on_note(text)
        return result

    def _owner(self, employee_id: str) -> dict:
        from ..agents.store import OrgStore
        store = OrgStore(Path(self.workspace.path) / "agents" / "agents.db")
        try:
            return store.get_employee(employee_id) or {}
        finally:
            store.close()

    def _send(self, to: str, subject: str, body: str, files: list) -> None:
        from ..agents import channels
        (self.mail_send or channels.send_email_smtp)(self.mail, to, subject, body, files)

    def _make_document(self, item: dict) -> str:
        """Run the calendar workflows; without one, write the document and email it."""
        flows = [f for f in self.workflows() if any(
            (n.get("config") or {}).get("mode") == "Document calendar"
            for n in self.schedule_nodes(f))]
        if flows:
            for flow in flows:
                outcome = self._execute(flow, mode="calendar", initial={"doc": dict(item)})
                if outcome["status"] == "error":
                    raise RuntimeError(outcome.get("error") or "the workflow failed")
            return f"Calendar workflow ran for {item['title']}."
        from . import ai, office_files as of
        provider = ai.default_provider_id()
        if not provider:
            raise ValueError("No AI provider is set up.")
        text = ai.generate_reply(provider, f"Write the document '{item['title']}' due "
                                 f"{item['due']}. {item['brief']} Plain text. Do not invent figures.")
        create = of.word_create if item["format"] == "docx" else of.pdf_create
        name = re.sub(r"[^A-Za-z0-9]+", "_", item["title"]).strip("_") or item["id"]
        made = create(self.workspace, f"reports/{name}_{item['due']}.{item['format']}",
                      item["title"], text)
        email = str(self._owner(item["owner"]).get("email") or "")
        if not email or self.mail is None or not self.mail.can_send_email:
            return f"Saved {item['title']}, but it could not be emailed."
        self._send(email, f"{item['title']} (due {item['due']})", "Your draft is attached.",
                   [made["path"]])
        return f"Prepared {item['title']} and emailed it to {email}."

    def _run(self, flow: dict) -> dict:
        return self._execute(flow, mode="schedule")

    def _execute(self, flow: dict, *, mode: str, initial: dict | None = None,
                 start: str = "", start_port: int = 0) -> dict:
        record = self.runs.start(flow, mode) if self.runs is not None else {"id": "run_local"}
        integrations = IntegrationStore(WorkspaceJson(self.workspace, "integrations/custom.json"))

        def custom_lookup(key: str) -> dict | None:
            return (integrations.get(key) or {}).get("config")

        try:
            outcome = Executor(
                flow, dry_run=False, approvals=self.approvals, run_id=record["id"],
                connections=ConnectionStore(self.workspace), custom_lookup=custom_lookup,
                mail=self.mail, mail_send=self.mail_send, mail_fetch=self.mail_fetch,
                workspace=self.workspace, agent_runner=self.agent_runner,
                should_stop=lambda: False).run(initial, start=start, start_port=start_port)
        except Exception as exc:              # noqa: BLE001 - saved on the run record
            outcome = {"status": "error", "steps": [], "error": str(exc), "finished": ""}
        if self.runs is not None:
            saved = dict(record)
            saved.update(status=outcome["status"], steps=outcome.get("steps", []),
                         finished=outcome.get("finished", ""))
            self.runs.save(saved)
        return outcome

    # -- after an approval -------------------------------------------------
    def _flow_by_id(self, flow_id: str) -> dict | None:
        if self.workspace is None or not flow_id:
            return None
        for stem in self.workspace.flow_stems():
            try:
                flow = self.workspace.load_flow(stem)
            except Exception:                 # one bad file must not stop the others
                continue
            if isinstance(flow, dict) and flow.get("id") == flow_id:
                return flow
        return None

    def notify_decisions(self, result: dict | None = None) -> list[dict]:
        """Email each decided request back to the mailbox the agents send from, once."""
        result = result if result is not None else {"notes": []}
        if self.approvals is None:
            return []
        done = []
        for record in self.approvals.store.list():
            if record.get("status") not in (APPROVED, REJECTED, "expired"):
                continue
            if record.get("decision_sent"):
                continue
            if not (record.get("flow_id") and record.get("node_id")):
                continue
            send = ((lambda cfg, address, subject, body: self.mail_send(
                cfg, address, subject, body, [])) if self.mail_send else None)
            note = send_decision_email(self.mail, record, send=send)
            record["decision_sent"] = datetime.now().isoformat(timespec="seconds")
            saved = self.approvals.save(record)
            done.append(saved)
            result["notes"].append(f"Approval {record['id']}: {note}")
        return done

    def resume_decided(self, result: dict | None = None) -> list[dict]:
        """Continue each decided workflow once: claim the record, then run it.

        The claim is written under the record lock before the run starts, so the
        scheduler tick and the answer page cannot both continue the same workflow.
        A run that fails is marked ``failed`` and is not tried again on every tick.
        """
        result = result if result is not None else {"notes": []}
        if self.approvals is None or self.runs is None or self.workspace is None:
            return []
        done = []
        for listed in self.approvals.store.list():
            if listed.get("status") not in (APPROVED, REJECTED, "expired"):
                continue
            if listed.get("resumed"):
                continue
            if not (listed.get("flow_id") and listed.get("node_id")):
                continue
            flow = self._flow_by_id(listed["flow_id"])
            if flow is None or not any(n.get("id") == listed["node_id"]
                                       for n in flow.get("nodes") or []):
                continue
            claimed = self._claim(listed["id"])
            if claimed is None:
                continue                  # another thread took it first
            if claimed["status"] == "expired":
                with self.approvals.store.lock(claimed["id"]):
                    record = self.approvals.store.get(claimed["id"]) or claimed
                    record["resumed"] = "expired"
                    self.approvals.save(record)
                done.append(record)
                result["notes"].append(
                    f"Approval {claimed['id']} expired: the workflow was not continued.")
                continue
            initial = dict(claimed.get("context") or {})
            initial["approval"] = claimed
            initial["approval_id"] = claimed["id"]
            approved = claimed["status"] == APPROVED
            try:
                outcome = self._execute(flow, mode="approval", initial=initial,
                                        start=claimed["node_id"],
                                        start_port=0 if approved else 1)
            except Exception as exc:          # noqa: BLE001 - marked on the record
                outcome = {"status": "error", "steps": [], "error": str(exc)}
            record = self._finish_claim(claimed["id"], outcome)
            done.append(record)
            written = self.approvals.table_note()
            result["notes"].append(
                f"Approval {record['id']} {record['status']}: workflow "
                f"'{flow.get('name') or flow.get('id')}' {outcome['status']}."
                + (" " + written if written else ""))
            if outcome["status"] == "error":
                result["errors"].append(
                    f"After approval {record['id']}: {outcome.get('error', '')}")
        return done

    def notify_next_approver(self, result: dict | None = None) -> list[dict]:
        """In order: email the next approver once the person before has answered."""
        result = result if result is not None else {"notes": [], "errors": []}
        if (self.approvals is None or self.workspace is None or self.mail is None
                or not getattr(self.mail, "can_send_email", False)):
            return []
        from . import approval_links, approval_online
        from .node_config import APPROVAL_MODES

        base = approval_links.answer_for_workspace(self.workspace)
        sent = []
        for record in self.approvals.pending():
            if record.get("mode") != APPROVAL_MODES[2]:
                continue
            waiting = [s for s in record.get("steps") or [] if s.get("status") == "pending"]
            if not waiting:
                continue
            step = waiting[0]
            email = str(step.get("email") or "").strip().lower()
            told = {str(e).strip().lower() for e in record.get("notified") or []}
            if not email or email in told:
                continue
            pairs: list[tuple[str, str]] = []
            try:
                if record.get("online"):
                    links = approval_online.register(self.workspace, record["online"],
                                                     record, [email])
                    if links.get(email):
                        pairs = [("Review and answer", links[email])]
                elif base:
                    pairs = approval_links.buttons(self.workspace, base, record["id"], email)
            except Exception as exc:          # noqa: BLE001 - shown in the tick
                result["errors"].append(f"Next approver {email}: {exc}")
                continue
            code = record["id"]
            text = (f"Please review and approve.\n\nApproval {code} for "
                    f"{record.get('flow') or 'a workflow'}.\n"
                    f"{record.get('message') or ''}\n\nYou are the next approver.")
            if pairs:
                text += "\n\n" + "\n".join(f"{label}: {address}" for label, address in pairs)
            else:
                text += f"\n\nReply APPROVE {code} or REJECT {code} <reason>."
            try:
                if self.mail_send is not None:
                    self.mail_send(self.mail, email, f"Approval needed: {code}", text, [])
                else:
                    from ..agents import channels
                    channels.send_email_smtp(self.mail, email, f"Approval needed: {code}",
                                             text, [])
            except Exception as exc:          # noqa: BLE001 - shown in the tick
                result["errors"].append(f"Next approver {email}: {exc}")
                continue
            record["notified"] = sorted(told | {email})
            sent.append(self.approvals.save(record))
            result["notes"].append(
                f"Approval {code}: the next approver, {email}, was emailed.")
        return sent

    def _claim(self, approval_id: str) -> dict | None:
        """Take one decided request, so only one thread continues its workflow."""
        with self.approvals.store.lock(approval_id):
            record = self.approvals.store.get(approval_id)
            if not isinstance(record, dict) or record.get("resumed"):
                return None
            if record.get("status") not in (APPROVED, REJECTED, "expired"):
                return None
            record["resumed"] = "claiming"
            return self.approvals.save(record)

    def _finish_claim(self, approval_id: str, outcome: dict) -> dict:
        """Mark the claimed request done, or failed, after the run."""
        with self.approvals.store.lock(approval_id):
            record = self.approvals.store.get(approval_id) or {}
            if outcome.get("status") == "error":
                record["resumed"] = "failed"
                record["resume_error"] = str(outcome.get("error") or "")[:500]
            else:
                record["resumed"] = datetime.now().isoformat(timespec="seconds")
                record.pop("resume_error", None)
            return self.approvals.save(record)

    # -- approvals answered by email or WhatsApp -------------------------
    def check_approval_replies(self, result: dict | None = None) -> list[dict]:
        """Apply ``APPROVE ap_xxx`` / ``REJECT ap_xxx`` answers from the inbox."""
        result = result if result is not None else {"notes": []}
        if self.approvals is None or self.mail is None or not self.mail.can_receive_email:
            return []
        from ..agents import channels
        from ..agents.store import OrgStore

        database = Path(self.workspace.path) / "agents" / "agents.db"
        store = OrgStore(database) if database.exists() else OrgStore(":memory:")
        try:
            people = {str(p.get("email") or "").strip().lower(): p
                      for p in store.list_employees(active_only=False)}
        finally:
            store.close()
        reader = self.mail_fetch or (lambda cfg, **kw: channels.fetch_mail(cfg, **kw))
        messages = reader(self.mail, limit=20, unread_only=True, mark_read=True)
        applied = []
        for message in messages:
            decision = parse_approval_reply(message.get("subject", ""), message.get("text", ""))
            if decision is None:
                from . import doc_calendar
                sender = str(message.get("from", "")).strip().lower()
                words = f"{message.get('subject', '')}\n{message.get('text', '')}"
                if people.get(sender) and doc_calendar.TRIGGER.search(words):
                    reply = doc_calendar.prompt(self.workspace, people[sender]["id"], words)
                    self._send(sender, "Your document calendar", reply, [])
                continue
            approval_id, approved = decision
            address = str(message.get("from", "")).strip().lower()
            person = people.get(address)
            try:
                if person:
                    record = self.approvals.decide(approval_id, person["id"], approved,
                                                   comment="Answered by message",
                                                   employee_name=str(person.get("name") or ""),
                                                   employee_email=str(person.get("email") or ""))
                else:
                    # The sender may not be in the staff list yet. The address must still
                    # be one of the approvers on the request, so the answer is applied.
                    record = self.approvals.decide(approval_id, "", approved,
                                                   comment="Answered by message",
                                                   employee_email=address)
            except (KeyError, ValueError):
                continue
            applied.append(record)
            written = self.approvals.table_note()
            result["notes"].append(
                f"Approval {approval_id} {record['status']} by message from {message.get('from', '')}."
                + (" " + written if written else ""))
        return applied
