"""Runs a workflow: walks the graph from its trigger and performs each step.

* HTTP Request and integration nodes build real requests from their settings
  (method, URL, auth, query, headers, body) and send them through ``transport``.
* ``dry_run=True`` (the default) sends nothing; each request is described and answered with
  an empty ``{"dry_run": true}`` result, so a flow can be tested safely.
* If nodes follow the true/false branch; approval nodes create a request in ``approvals/`` and
  pause that branch; agents pass data through and note which owner they act for.
* Task nodes are plain office steps in words; the run records them for the agent.
* Send email and Read mailbox use the project's own mailbox (Settings → Channels), so an AI
  workflow can write and read mail with no extra service.
* Word, PDF and Excel nodes make real files in the project's documents folder, and a
  database node reads and changes rows in a SQLite file in the project.
* A test run never writes: it makes no file, sends no mail and changes no row. It does read
  (mail, files, database rows), so a person sees real data without any side effect.
* Code and database *integration* nodes are reported as skipped for now.

Plain Python, no Qt. ``on_step`` is called after every step so a UI can follow along.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import node_config as nc
from .datastore import now_iso
from .runs import mask

_TOKEN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


@dataclass
class Response:
    status: int
    body: object = None
    headers: dict = field(default_factory=dict)


def urllib_transport(req: dict) -> Response:
    data = req.get("body")
    raw = None if data is None else (data if isinstance(data, bytes) else str(data).encode("utf-8"))
    headers = dict(req.get("headers") or {})
    headers.setdefault("User-Agent", "OfficeMind")     # some firewalls refuse unnamed clients
    request = urllib.request.Request(req["url"], data=raw, method=req["method"], headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=req.get("timeout", 30)) as r:   # noqa: S310
            return Response(r.status, _parse(r.read()), dict(r.headers))
    except urllib.error.HTTPError as exc:
        return Response(exc.code, _parse(exc.read()), dict(exc.headers))


def _parse(raw: bytes):
    text = raw.decode("utf-8", "replace")
    try:
        return json.loads(text)
    except ValueError:
        return text


# ----------------------------------------------------------------- templating
def lookup(context: dict, path: str):
    cur = context
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def render(text, context: dict) -> str:
    def sub(m):
        v = lookup(context, m.group(1))
        return "" if v is None else (v if isinstance(v, str) else json.dumps(v))
    return _TOKEN.sub(sub, str(text))


def _typed(value: str, kind: str, context: dict):
    text = render(value, context)
    try:
        if kind == "number":
            return float(text) if "." in text else int(text)
        if kind == "boolean":
            return text.strip().lower() in ("1", "true", "yes")
        if kind == "json":
            return json.loads(text or "null")
    except ValueError:
        pass
    return text


# ----------------------------------------------------------------- requests
def _inherit_auth(connection: dict) -> dict:
    """Auth taken from the integration's connection settings."""
    headers = {}
    if connection.get("token"):
        headers["Authorization"] = f"Bearer {connection['token']}"
    elif connection.get("username"):
        raw = f"{connection['username']}:{connection.get('password', '')}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    elif connection.get("header_name") and connection.get("api_key"):
        headers[connection["header_name"]] = connection["api_key"]
    elif connection.get("api_key"):
        headers["Authorization"] = f"Bearer {connection['api_key']}"
    elif connection.get("client_id") and connection.get("client_secret"):
        raw = f"{connection['client_id']}:{connection['client_secret']}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    if connection.get("merchant_id"):
        headers.setdefault("X-Merchant-Id", connection["merchant_id"])
    return headers


def build_request(ep: dict, connection: dict | None, context: dict) -> dict:
    connection = connection or {}
    url = render(ep.get("url", ""), context)
    if url.startswith("/"):
        url = connection.get("url", "").rstrip("/") + url
    query = {render(r["key"], context): render(r.get("value", ""), context)
             for r in ep.get("query", []) if r.get("key")}
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    headers = {}
    auth = ep.get("auth", {})
    mode = auth.get("mode", "None")
    if mode == "Inherit":
        headers.update(_inherit_auth(connection))
    elif mode == "Bearer token":
        headers["Authorization"] = f"Bearer {auth.get('token', '')}"
    elif mode == "Basic":
        raw = f"{auth.get('username', '')}:{auth.get('password', '')}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    elif mode == "API key":
        headers[auth.get("header") or "X-API-Key"] = auth.get("key", "")
    for r in ep.get("headers", []):
        if r.get("key"):
            headers[render(r["key"], context)] = render(r.get("value", ""), context)
    body, bmode = None, ep.get("body_mode", "None")
    if ep.get("method") in ("POST", "PUT", "PATCH", "DELETE"):
        if bmode == "Fields":
            body = json.dumps({r["key"]: _typed(r.get("value", ""), r.get("type", "text"), context)
                               for r in ep.get("body", []) if r.get("key")})
            headers.setdefault("Content-Type", "application/json")
        elif bmode == "Raw JSON" and ep.get("raw", "").strip():
            body = render(ep["raw"], context)
            headers.setdefault("Content-Type", "application/json")
        elif bmode == "Form":
            body = urllib.parse.urlencode({r["key"]: render(r.get("value", ""), context)
                                           for r in ep.get("body", []) if r.get("key")})
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    return {"method": ep.get("method", "GET"), "url": url, "headers": headers, "body": body,
            "timeout": ep.get("timeout", 30)}


def _ok(status: int, spec: str) -> bool:
    for part in (spec or "200-299").split(","):
        part = part.strip()
        if "-" in part:
            lo, _, hi = part.partition("-")
            if lo.isdigit() and hi.isdigit() and int(lo) <= status <= int(hi):
                return True
        elif part.isdigit() and int(part) == status:
            return True
    return False


# ----------------------------------------------------------------- conditions
def _cmp(left: str, op: str, right: str) -> bool:
    def num(x):
        try:
            return float(x)
        except ValueError:
            return None
    if op == "equals":
        return left == right
    if op == "not equals":
        return left != right
    if op == "contains":
        return right in left
    if op == "does not contain":
        return right not in left
    if op == "starts with":
        return left.startswith(right)
    if op == "ends with":
        return left.endswith(right)
    if op in ("greater than", "less than"):
        a, b = num(left), num(right)
        return a is not None and b is not None and (a > b if op == "greater than" else a < b)
    if op == "is empty":
        return not left.strip()
    if op == "is not empty":
        return bool(left.strip())
    if op == "is true":
        return left.strip().lower() in ("true", "1", "yes")
    if op == "is false":
        return left.strip().lower() in ("false", "0", "no", "")
    return False


def evaluate(config: dict, context: dict) -> bool:
    results = [_cmp(render(r.get("left", ""), context), r.get("op", "equals"), render(r.get("right", ""), context))
               for r in config.get("rules", []) if r.get("left", "").strip()]
    if not results:
        return True
    return any(results) if config.get("combine") == "OR" else all(results)


# ----------------------------------------------------------------- executor
class Executor:
    def __init__(self, flow: dict, *, transport: Callable[[dict], Response] = urllib_transport,
                 dry_run: bool = True, approvals=None, run_id: str = "",
                 on_step: Callable[[dict], None] | None = None, should_stop: Callable[[], bool] = lambda: False,
                 connections=None, custom_lookup: Callable[[str], dict | None] | None = None,
                 mail=None, mail_send=None, mail_fetch=None, workspace=None, agent_runner=None):
        self.connections, self.custom_lookup = connections, custom_lookup
        self.mail, self.mail_send, self.mail_fetch = mail, mail_send, mail_fetch
        self.workspace, self.agent_runner = workspace, agent_runner
        self.flow, self.transport, self.dry_run = flow, transport, dry_run
        self.approvals, self.run_id = approvals, run_id
        self.on_step, self.should_stop = on_step or (lambda s: None), should_stop
        # Files this run made. A later Send email step attaches them on its own.
        self.created_documents: list[str] = []
        self.nodes = {n["id"]: n for n in flow["nodes"]}
        self.out: dict[str, list[tuple[int, str]]] = {}
        for e in flow["edges"]:
            self.out.setdefault(e["from"], []).append((int(e.get("port", 0)), e["to"]))

    def run(self, initial: dict | None = None, *, start: str = "", start_port: int = 0) -> dict:
        """Walk the graph from the trigger, or from ``start`` after an approval."""
        started = time.time()
        steps, status = [], "success"
        context = dict(initial or {})
        # Every live run first makes the folders its documents belong in:
        # documents/<role>/, documents/<role>/reports/ and documents/reports/.
        if not self.dry_run and self.workspace is not None:
            from . import office_files as of
            agent_id = self.flow.get("links", {}).get("agent_id", "")
            role = nc.role_folder(agent_id) if agent_id else ""
            try:
                of.ensure_run_folders(self.workspace, role)
            except OSError:
                pass                     # a read-only disk must not stop the run
        # A run that continues after an approval keeps the files the first part made,
        # so a later email still attaches them.
        carried = context.get("created_documents")
        if isinstance(carried, list):
            self.created_documents = [str(p) for p in carried if str(p or "").strip()]
        # Read the Database node of this workflow: its type, its address and its table.
        # The table is made here, before the first step, so every step can use it.
        if start:
            queue = [(target, context) for port, target in self.out.get(start, [])
                     if port == int(start_port)]
        else:
            triggers = [n for n in self.flow["nodes"] if n.get("trigger")] or \
                       [n for n in self.flow["nodes"]
                        if not any(e["to"] == n["id"] for e in self.flow["edges"])]
            queue = [(t["id"], context) for t in sorted(triggers, key=lambda n: n.get("x", 0))[:1]]
        seen = set()
        while queue and not self.should_stop():
            node_id, ctx = queue.pop(0)
            if node_id in seen:
                continue
            seen.add(node_id)
            step = self._step(self.nodes[node_id], ctx)
            steps.append(step)
            self.on_step(step)
            if step["status"] == "error":
                status = "error"
                break
            if step["status"] == "waiting":
                status = "waiting"
                continue
            for port, target in self.out.get(node_id, []):
                if step.get("port") is None or step["port"] == port:
                    queue.append((target, step["context"]))
        if self.should_stop():
            status = "stopped"
        return {"status": status, "steps": [{k: v for k, v in s.items() if k != "context"} for s in steps],
                "finished": now_iso(), "duration_ms": int((time.time() - started) * 1000)}

    def _api_url(self) -> str:
        """The API address on the flow's Database node, or ''."""
        for node in self.flow.get("nodes") or []:
            if node.get("type") == "db_data":
                url = str((node.get("config") or {}).get("api_url") or "").strip()
                if url.lower().startswith("https://"):
                    return "https://" + url[8:].split("/")[0]
        return ""



    # -- one node
    def _step(self, node: dict, ctx: dict) -> dict:
        t0 = time.time()
        key, cfg = node["type"], node.get("config") or nc.default_config(node["type"])
        step = {"node_id": node["id"], "name": node.get("name", key), "type": key, "status": "success",
                "started": now_iso(), "context": ctx, "requests": [], "note": ""}
        try:
            getattr(self, "_do_" + nc.profile_for(key), self._do_skip)(node, cfg, ctx, step)
        except Exception as exc:                                    # noqa: BLE001 - reported on the step
            step["status"], step["note"] = "error", str(exc) or exc.__class__.__name__
        step["duration_ms"] = int((time.time() - t0) * 1000)
        return step

    def _do_skip(self, node, cfg, ctx, step):
        step["status"], step["note"] = "skipped", "Not supported by the executor yet."

    def _do_manual(self, node, cfg, ctx, step):
        step["context"] = {**{r["key"]: r.get("value", "") for r in cfg.get("sample", []) if r.get("key")}, **ctx}

    _do_webhook = _do_schedule = _do_manual

    def _do_task(self, node, cfg, ctx, step):
        """A plain office step: the agent does it, the run records what it was."""
        text = render(cfg.get("instruction", ""), ctx).strip()
        if not text:
            raise ValueError("This step has no instruction. Open it on the canvas and write what to do.")
        owner = nc.owner_of(self.flow.get("links", {}).get("agent_id", ""))
        step["note"] = (f"For {owner['name']}'s agent: " if owner else "For the agent: ") + text[:120]
        step["context"] = {**ctx, cfg.get("save_as") or "step": text}

    def _do_agent(self, node, cfg, ctx, step):
        agent_id = cfg.get("agent_id") or self.flow.get("links", {}).get("agent_id", "")
        owner = nc.owner_of(agent_id)
        step["note"] = f"Acting for {owner['name']}" if owner else "No agent chosen"
        # Older flows and some AI plans keep a routine as one plain line of text.
        routines = [r if isinstance(r, dict) else {"name": "Work steps", "steps": [{"text": str(r)}]}
                    for r in (cfg.get("routines") or [])]
        step["context"] = {**ctx, "owner": owner.get("name", ""),
                          "owner_position": owner.get("position", ""),
                          "agent_id": agent_id, "routines": routines}
        if routines:
            steps = sum(len(r.get("steps", [])) for r in routines)
            step["note"] += f"; {len(routines)} routine(s), {steps} step(s) understood"
        over = (cfg.get("approval_over") or "").strip()
        amount = lookup(ctx, "amount")
        try:
            if over and amount is not None and float(amount) > float(over):
                step["note"] += f"; amount is above {over}: owner approval needed"
        except (TypeError, ValueError):
            pass
        # The agent does the work with the tools that are turned on (Word, PDF, Excel, mail,
        # files, commands). A test run never uses tools, so nothing changes by accident.
        text = render(cfg.get("instruction", ""), ctx).strip()
        # A routine step has no node of its own: the agent reads its words here and does it.
        for routine in routines:
            for item in routine.get("steps", []):
                line = str(item.get("text") or "").strip()
                if line and line not in text:
                    text = (text + "\n" if text else "") + "- " + line
        if not text:
            return
        # The AI sees the Database node of the workflow: the type, the address and the
        # table. A live step works in that table; a test step only reads the details.
        database = step["context"].get("database")
        if isinstance(database, dict) and database.get("ready"):
            text = (f"The workflow database is {database.get('engine')} at "
                    f"{database.get('connection')}, table {database.get('table')}. "
                    f"The table is ready.\n" + text)
        approval = step["context"].get("approval")
        if isinstance(approval, dict) and approval.get("status"):
            text += (f"\nThe approval {approval.get('id')} is {approval.get('status')}"
                     f" by {approval.get('decided_by') or 'a person'}. Continue the work.")
        step["context"] = {**step["context"], cfg.get("save_as") or "agent_result": text}
        if not cfg.get("use_tools"):
            return
        if self.dry_run:
            step["note"] += "; test run: tools are not used"
            return
        if self.agent_runner is None:
            step["note"] += "; no AI provider is set up, so the tools were not used"
            return
        try:
            result = self.agent_runner(text, cfg.get("ai_provider_id") or "", ctx)
        except Exception as exc:                                # noqa: BLE001 - reported on the step
            raise RuntimeError(f"The agent could not do the work: {exc}") from exc
        reply = str(result.get("reply") or "").strip()
        steps = result.get("steps") or []
        step["context"][cfg.get("save_as") or "agent_result"] = result
        if steps:
            step["requests"].extend({k: v for k, v in item.items() if k in ("tool", "ok", "path")}
                                    for item in steps)
            self.created_documents.extend(str(item["path"]) for item in steps
                                          if item.get("ok") and item.get("path"))
        step["note"] += f"; {len(steps)} tool step(s)" if steps else ""
        if reply:
            step["note"] += f": {reply[:160]}"

    def _do_if(self, node, cfg, ctx, step):
        result = evaluate(cfg, ctx)
        step["port"], step["note"] = (0 if result else 1), "true" if result else "false"

    def _do_approval(self, node, cfg, ctx, step):
        if self.approvals is None or self.dry_run:
            step["note"] = "Dry run: approval request not created."
            return
        record = self.approvals.create(
            flow_id=self.flow["id"], flow_name=self.flow.get("name", ""),
            run_id=self.run_id, node_id=node["id"], config=cfg,
            context={**ctx, "created_documents": list(self.created_documents)},
            owner_lookup=self._owner_person)
        if not record.get("steps"):
            # Never pass an approval with nobody to answer it.
            raise ValueError("This approval step has no approver. Choose at least one "
                             "approver, then run again.")
        step["context"] = {**ctx, "approval": record, "approval_id": record["id"]}
        step["status"], step["note"] = "waiting", f"Waiting for approval {record['id']}"
        note = self._notify_approval(record, cfg)
        if note:
            step["note"] += " · " + note

    def _notify_approval(self, record: dict, cfg: dict) -> str:
        """Tell the approvers by email or message, so they can answer from their phone.

        "In app" also sends the email when the project mailbox is ready, because a
        scheduled run often needs an answer from a phone, away from the desktop app.
        """
        from . import approval_links, approval_online

        via = str(cfg.get("notify_via") or "In app")
        if self._api_url():
            cfg = {**cfg, "answer_url": self._api_url()}
        code = record["id"]
        base = approval_links.answer_url(cfg)
        online = (self.workspace is not None and approval_online.is_online(base))
        can_click = self.workspace is not None and bool(approval_links.token(
            self.workspace, code, "approve", ""))
        lines = [str(cfg.get("message") or "Please review and approve."), "",
                 f"Approval {code} for {record.get('flow') or 'a workflow'}."]
        lines.append("Click Approve or Reject below. You do not need to reply to this email."
                     if can_click else
                     f"Reply APPROVE {code} or REJECT {code} <reason>.")
        body = "\n".join(lines)
        recipients = self._approver_contacts(cfg)
        emails = [(name, email) for name, email, _phone in recipients if email]
        if record.get("mode") == nc.APPROVAL_MODES[2]:
            # In order: only the first waiting approver gets the email now.
            waiting = [s for s in record.get("steps") or [] if s.get("status") == "pending"]
            if waiting:
                first = str(waiting[0].get("email") or "").strip().lower()
                emails = [(n, e) for n, e in emails if e.strip().lower() == first]
                if not emails and first:
                    emails = [(str(waiting[0].get("employee") or first), first)]
        from ..agents import channels
        if via in ("In app", "Email"):
            if not emails:
                return ("No approver has an email address, so no approval email was sent."
                        if via == "Email" else "")
            if self.mail is None or not self.mail.can_send_email:
                return (("No mailbox is ready, so the request was not emailed. "
                         "Open Settings → Channels and save the mail details.")
                        if via == "Email" else "")
            files = list(self.created_documents)
            reply_to = str(getattr(self.mail, "mail_from", "") or
                           getattr(self.mail, "smtp_user", "")).strip()
            sent, addresses, failures = 0, [], []
            links, online_error = {}, ""
            if online:
                online_error = self._online_table(base, record)
                try:
                    links = approval_online.register(self.workspace, base, record,
                                                     [e for _n, e in emails])
                    record["online"] = base
                    self.approvals.save(record)
                    online_error += self._push_online_row(base, record)
                except Exception as exc:            # noqa: BLE001 - shown on the step
                    online_error = f" Online approval failed: {exc}"
                    body = body.replace(
                        "Click Approve or Reject below. You do not need to reply to this email.",
                        f"Reply APPROVE {code} or REJECT {code} <reason>.")
            for _name, email in emails:
                # Each approver gets their own links, so one click answers as that person.
                if online:
                    url = links.get(email)
                    pairs = [("Review and answer", url)] if url else []
                else:
                    pairs = approval_links.buttons(self.workspace, base, code, email) if base else []
                html = _approval_html(body, code, reply_to, pairs)
                text = body
                if pairs:
                    text += "\n\n" + "\n".join(f"{label}: {address}" for label, address in pairs)
                try:
                    if self.mail_send is not None:
                        self.mail_send(self.mail, email, f"Approval needed: {code}", text, files)
                    else:
                        channels.send_email_smtp(self.mail, email, f"Approval needed: {code}",
                                                 text, files, html=html)
                except Exception as exc:            # noqa: BLE001 - shown on the step
                    failures.append(f"{email}: {exc}")
                    continue
                sent += 1
                addresses.append(email)
            if addresses:
                # In order mode, this stops the next person getting the email twice.
                record["notified"] = sorted(
                    {str(e).strip().lower() for e in (record.get("notified") or [])}
                    | {a.strip().lower() for a in addresses})
                self.approvals.save(record)
            note = (f"Emailed {sent} approver(s): {', '.join(addresses)}" if sent
                    else "The approval email did not go out.")
            note += online_error
            if failures:
                note += " " + "; ".join(failures)[:300]
            return ("Also " + note[0].lower() + note[1:]) if via == "In app" and sent else note
        if self.mail is None or not self.mail.can_message:
            return "No messaging channel is ready, so the request was not sent."
        sent = 0
        for _name, _email, phone in recipients:
            if not phone:
                continue
            if self.mail.can_use_custom_messaging:
                channels.send_via_integration(self.mail.messaging_integration_id, phone, body)
            else:
                channels.send_whatsapp_cloud(self.mail, phone, body)
            sent += 1
        return f"Messaged {sent} approver(s)" if sent else "No approver has a phone number."

    def _online_table(self, base: str, record: dict) -> str:
        """Point the request at the table the admin pushed; '' when it is ready."""
        from . import approval_schema

        try:
            schema = approval_schema.load(self.workspace)
            answer = approval_schema.check(self.workspace, base, schema)
        except Exception as exc:                # noqa: BLE001 - shown on the step
            return f" The online table was not checked: {exc}"
        if not answer.get("exists"):
            return (f" The online table '{schema['name']}' is not there. Define it and "
                    "push it from the Approvals page.")
        record["online_table"] = schema["name"]
        return ""

    def _push_online_row(self, base: str, record: dict) -> str:
        """Write the request row into the admin's online table."""
        from . import approval_schema
        from .approval_table import row_of

        if not record.get("online_table"):
            return ""
        try:
            approval_schema.push_row(self.workspace, base, row_of(record),
                                     approval_schema.load(self.workspace))
            return ""
        except Exception as exc:                # noqa: BLE001 - shown on the step
            return f" The online table did not take the row: {exc}"

    def _approver_contacts(self, cfg: dict) -> list[tuple[str, str, str]]:
        """(name, email, phone) of the employee behind each approver agent."""
        out = []
        for agent_id in cfg.get("approvers") or []:
            fallback = nc.owner_of(agent_id)
            person = self._owner_person(agent_id) or fallback
            name = person.get("name") or fallback.get("name") or nc.describe_approver(agent_id)
            email = str(person.get("email") or "").strip()
            phone = str(person.get("phone") or "").strip()
            out.append((name, email, phone))
        if not any(email or phone for _name, email, phone in out):
            # No approver can be reached: ask the person the workflow's agent works for.
            owner_id = self.flow.get("links", {}).get("agent_id", "")
            person = self._owner_person(owner_id) or nc.owner_of(owner_id)
            if person:
                out.append((str(person.get("name") or ""),
                            str(person.get("email") or "").strip(),
                            str(person.get("phone") or "").strip()))
        return out

    def _owner_person(self, agent_id: str) -> dict:
        """The employee in the project's staff list; the sample list only as a fallback."""
        if agent_id and self.workspace is not None:
            try:
                from ..agents.store import OrgStore
                database = Path(self.workspace.path) / "agents" / "agents.db"
                if not database.exists():
                    return {}
                store = OrgStore(database)
                try:
                    agent = store.get_agent(agent_id)
                    return (store.get_employee(agent["employee_id"]) if agent else None) or {}
                finally:
                    store.close()
            except Exception:       # a missing project must not stop the run
                return {}
        return {}

    def _connection(self, key, cfg) -> dict:
        """Settings of the saved connection the node points to (central), else older inline ones."""
        if cfg.get("connection_id") and self.connections is not None:
            values = self.connections.values(cfg["connection_id"])
            if not values:
                raise ValueError("The connection this step uses was removed. Choose another one.")
            return values
        if self.custom_lookup is not None and self.custom_lookup(key):
            return self.custom_lookup(key)
        return cfg.get("connection", {})

    def _calls(self, key, cfg):
        if nc.profile_for(key) == "http":
            return [cfg], {}
        eps, connection = cfg.get("endpoints", []), self._connection(key, cfg)
        if cfg.get("run_mode", "").startswith("All"):
            return eps, connection
        chosen = next((e for e in eps if e["id"] == cfg.get("active_endpoint")), eps[0] if eps else None)
        return ([chosen] if chosen else []), connection

    def _do_http(self, node, cfg, ctx, step):
        if nc.profile_for(node["type"]) == "integration" and not nc.has_endpoints(node["type"]):
            return self._do_skip(node, cfg, ctx, step)
        calls, connection = self._calls(node["type"], cfg)
        if not calls:
            raise ValueError("No endpoint is set up for this step.")
        problems = nc.problems(node["type"], cfg)
        if problems:
            raise ValueError(problems[0])
        context = dict(ctx)
        for ep in calls:
            req = build_request(ep, connection, context)
            step["requests"].append(mask({k: v for k, v in req.items() if k != "timeout"}))
            if self.dry_run:
                res = Response(200, {"dry_run": True})
            else:
                res = None
                for _ in range(int(ep.get("retries", 0)) + 1):
                    res = self.transport(req)
                    if _ok(res.status, ep.get("success_codes", "")):
                        break
            if not _ok(res.status, ep.get("success_codes", "")):
                raise RuntimeError(f"{ep.get('name') or req['method']} returned HTTP {res.status}")
            context["last"] = res.body
            if ep.get("save_as"):
                context[ep["save_as"]] = res.body
        step["context"] = context
        step["note"] = "Dry run: nothing was sent." if self.dry_run else f"HTTP {res.status}"

    _do_integration = _do_http

    # -- mail through the project's own mailbox
    def _do_email(self, node, cfg, ctx, step):
        to = render(cfg.get("to", ""), ctx).strip()
        if not to or to == "{{owner_email}}":
            # "Automatic": write to the employee the agent works for.
            to = self._owner_email(cfg.get("agent_id") or
                                   self.flow.get("links", {}).get("agent_id", ""))
        subject = render(cfg.get("subject", ""), ctx).strip()
        body = render(cfg.get("body", ""), ctx)
        agent_id = cfg.get("agent_id") or self.flow.get("links", {}).get("agent_id", "")
        role = nc.role_folder(agent_id) if agent_id else ""
        files = [self._attachment(render(f, ctx), role)
                 for f in cfg.get("attachments") or [] if str(f).strip()]
        if cfg.get("attach_created", True):
            files += [p for p in self.created_documents if p not in files]
        if not to:
            raise ValueError("This step has no recipient. Enter who receives the email.")
        if not body.strip():
            raise ValueError("This step has no message body.")
        step["requests"].append(mask({"to": to, "subject": subject, "body": body,
                                      "attachments": files}))
        if files:
            step["note"] = f"With {len(files)} file(s)."
        if self.dry_run:
            step["note"] = f"Dry run: no email sent to {to}."
            return
        if self.mail is None:
            raise ValueError("No project mailbox is set up. Open Settings → Channels and add one.")
        from ..agents import channels
        sender = self.mail_send or (lambda mail_cfg, a, s, b, f: channels.send_email_smtp(
            mail_cfg, a, s, b, f))
        try:
            sender(self.mail, to, subject, body, files)
        except channels.DeliveryError as exc:
            raise RuntimeError(str(exc)) from exc
        step["note"] = f"Sent to {to}" + (f" with {len(files)} file(s)" if files else "")
        result = {"to": to, "subject": subject, "attachments": files}
        if cfg.get("save_as"):
            step["context"] = {**ctx, cfg["save_as"]: result}

    def _attachment(self, value: str, role: str) -> str:
        """A file to attach: a full path, or a name in the role/documents folder."""
        from . import office_files as of

        text = str(value or "").strip()
        if not text:
            return ""
        path = Path(text)
        if path.is_absolute() and path.is_file():
            return str(path)
        root = of.folder(self.workspace)
        names = [text]
        if role and "/" not in text.replace("\\", "/"):
            # Look in the role folder, its reports folder, and the older role folder name.
            names = [f"{role}/reports/{text}", f"{role}/{text}",
                     f"{role}_agent_documents/{text}", *names]
        for name in names:
            try:
                candidate = (root / name).resolve()
            except (OSError, ValueError):
                continue
            if candidate.is_file() and candidate.is_relative_to(root.resolve()):
                return str(candidate)
        return text

    def _document_name(self, relative: str, role: str) -> str:
        """A plain file name goes into the agent's role folder; a folder is kept."""
        text = str(relative or "").strip().replace("\\", "/").lstrip("/")
        if text and role and "/" not in text:
            return f"{role}/{text}"
        return text

    def _owner_email(self, agent_id: str) -> str:
        """The address of the employee this agent works for ("" when unknown)."""
        person = self._owner_person(agent_id)
        if person.get("email"):
            return str(person["email"]).strip()
        return str(nc.owner_of(agent_id).get("email") or "").strip()

    def _do_mailbox(self, node, cfg, ctx, step):
        folder = render(cfg.get("folder", "INBOX"), ctx).strip() or "INBOX"
        try:
            limit = max(1, int(render(cfg.get("limit", 10), ctx)))
        except (TypeError, ValueError):
            raise ValueError("The number of messages must be a whole number.") from None
        if self.mail is None:
            raise ValueError("No project mailbox is set up. Open Settings → Channels and add one.")
        from ..agents import channels
        reader = self.mail_fetch or (lambda mail_cfg, **kw: channels.fetch_mail(mail_cfg, **kw))
        # A test run reads the real mailbox but never marks mail as read.
        messages = reader(self.mail, limit=limit,
                          unread_only=bool(cfg.get("unread_only", True)),
                          mark_read=False if self.dry_run else bool(cfg.get("mark_read", True)),
                          folder=folder)
        step["context"] = {**ctx, cfg.get("save_as") or "mail": messages}
        step["note"] = (f"Test run: read {len(messages)} message(s) from {folder}, nothing marked read."
                        if self.dry_run else f"{len(messages)} message(s) from {folder}")

    # -- ready channels from Settings -> Channels (a Gmail node, a WhatsApp node)
    def _do_channel_email(self, node, cfg, ctx, step):
        if str(cfg.get("action", "")).startswith("Read"):
            return self._do_mailbox(node, cfg, ctx, step)
        return self._do_email(node, cfg, ctx, step)

    def _do_channel_message(self, node, cfg, ctx, step):
        to = render(cfg.get("to", ""), ctx).strip()
        message = render(cfg.get("message", ""), ctx).strip()
        if not to:
            raise ValueError("This step has no recipient. Enter the phone number to message.")
        if not message:
            raise ValueError("This step has no message text.")
        step["requests"].append(mask({"to": to, "message": message}))
        if self.dry_run:
            step["note"] = f"Dry run: no message sent to {to}."
            return
        if self.mail is None:
            raise ValueError("No messaging channel is set up. Open Settings → Channels and add one.")
        from ..agents import channels
        if self.mail.can_use_custom_messaging:
            channels.send_via_integration(self.mail.messaging_integration_id, to, message)
        elif self.mail.can_use_whatsapp:
            channels.send_whatsapp_cloud(self.mail, to, message)
        else:
            raise ValueError("No messaging channel is ready. Open Settings → Channels and add one.")
        step["note"] = f"Sent to {to}"
        if cfg.get("save_as"):
            step["context"] = {**ctx, cfg["save_as"]: {"to": to, "message": message}}

    # -- real office files (Word, PDF, Excel) in the project's documents folder
    def _do_word(self, node, cfg, ctx, step):
        return self._do_document(node, cfg, ctx, step, "word")

    def _do_pdf(self, node, cfg, ctx, step):
        return self._do_document(node, cfg, ctx, step, "pdf")

    def _do_excel(self, node, cfg, ctx, step):
        return self._do_document(node, cfg, ctx, step, "excel")

    def _do_document(self, node, cfg, ctx, step, kind: str):
        from . import office_files as of

        action = str(cfg.get("action") or "")
        agent_id = cfg.get("agent_id") or self.flow.get("links", {}).get("agent_id", "")
        role = nc.role_folder(agent_id) if agent_id else ""
        path = self._document_name(render(cfg.get("path", ""), ctx), role)
        source = render(cfg.get("source", ""), ctx).strip()
        destination = render(cfg.get("destination", ""), ctx).strip()
        if action == "Copy to folder":
            source, path = source or path, destination or path
        if not path:
            raise ValueError("This step has no file name. Open it on the canvas and enter one.")
        title = render(cfg.get("title", ""), ctx).strip()
        paragraphs = render(cfg.get("paragraphs", ""), ctx)
        # The Word/PDF nodes call it "table_headers"/"table_rows"; Excel uses "headers"/"rows".
        headers = render(cfg.get("table_headers") or cfg.get("headers") or "", ctx)
        rows_text = render(cfg.get("table_rows") or cfg.get("rows") or "", ctx)
        rows = [line for line in rows_text.splitlines() if line.strip()]
        sheet = render(cfg.get("sheet", ""), ctx).strip() or "Sheet1"
        save_as = cfg.get("save_as") or ("sheet" if kind == "excel" else "document")
        read_only = action in ("Read text", "Read rows")

        def run():
            if kind == "word":
                if action == "Create document":
                    return of.word_create(self.workspace, path, title, paragraphs, headers, rows)
                if action == "Read text":
                    return of.word_read(self.workspace, path)
                if action == "Replace text":
                    result = of.word_replace(self.workspace, path, render(cfg.get("find", ""), ctx),
                                              render(cfg.get("replace", ""), ctx))
                    result["text"] = result["detail"]
                    return result
            if kind == "pdf":
                if action == "Create PDF":
                    return of.pdf_create(self.workspace, path, title, paragraphs, headers, rows)
                if action == "Read text":
                    return of.pdf_read(self.workspace, path)
                if action == "Add page":
                    return of.pdf_add_page(self.workspace, path, title, paragraphs)
            if kind == "excel":
                if action == "Create sheet":
                    return of.excel_create(self.workspace, path, sheet, headers, rows)
                if action == "Read rows":
                    return of.excel_read(self.workspace, path, sheet,
                                         _whole(cfg.get("limit", 100), 100))
                if action == "Append rows":
                    return of.excel_append(self.workspace, path, sheet, rows)
                if action == "Update cells":
                    return of.excel_update(self.workspace, path, sheet, cfg.get("cells") or [])
            if action == "Copy to folder":
                return of.copy_file(self.workspace, source, path)
            raise ValueError(f"'{action}' is not a {kind} action.")

        if self.dry_run and not read_only:
            shown = source if action == "Copy to folder" else path
            step["note"] = (f"Test run: {shown} was not changed. Run it live to do the work."
                            if action != "Copy to folder" else
                            f"Test run: {shown} was not copied.")
            step["requests"].append({"action": action, "file": shown})
            return
        result = run()
        if not read_only and result.get("path"):
            self.created_documents.append(str(result["path"]))
        step["context"] = {**ctx, save_as: result}
        for field in ("text", "rows", "headers", "sheet"):
            if field in result:
                step["context"][field] = result[field]
        step["note"] = result.get("detail") or result.get("path", "")
        step["requests"].append({"action": action, "file": result.get("path", "")})

    # -- local database rows
    def _do_data(self, node, cfg, ctx, step):
        url = self._api_url()
        if not url:
            raise ValueError("Enter the https:// API address on the Database step.")
        if self.dry_run or self.workspace is None:
            step["note"] = "Test run: the approval API was not called."
            return
        from . import approval_online, approval_schema
        approval_online.health(self.workspace, url)
        schema = approval_schema.load(self.workspace)
        answer = approval_schema.check(self.workspace, url, schema)
        step["note"] = (
            "The approval API and the online table are reachable." if answer.get("exists")
            else f"The API answers, but the online table '{schema['name']}' is not there. "
                 "Define it and push it from the Approvals page.")


def _approval_html(body: str, code: str, reply_to: str,
                   links: list | None = None) -> str:
    """The approval email as HTML, with Approve and Reject buttons.

    With ``links`` (label, address) each button opens a page that writes the decision
    to the database. Without them the buttons answer by email, as older mails did.
    """
    import html as htmllib

    text = "".join(f"<p>{htmllib.escape(line)}</p>" for line in str(body or "").splitlines()
                   if line.strip())
    colours = {"Approve": "#1a7f37", "Reject": "#b42318"}
    pairs = [(label, address) for label, address in (links or []) if address]
    if pairs:
        made = []
        for label, address in pairs:
            colour = colours.get(label) or "#1f2430"
            made.append(
                f'<a href="{htmllib.escape(address, quote=True)}" '
                f'style="background:{colour};color:#ffffff;padding:10px 18px;'
                f'border-radius:6px;text-decoration:none;font-weight:600;'
                f'margin-right:10px">{htmllib.escape(label)}</a>')
        buttons = "".join(made)
    elif reply_to:
        def button(label: str, decision: str, colour: str) -> str:
            subject = urllib.parse.quote(f"{decision} {code}")
            note = urllib.parse.quote(f"I {decision.lower()} {code}")
            return (f'<a href="mailto:{reply_to}?subject={subject}&body={note}" '
                    f'style="background:{colour};color:#ffffff;padding:10px 18px;'
                    f'border-radius:6px;text-decoration:none;font-weight:600;'
                    f'margin-right:10px">{label}</a>')
        buttons = button("Approve", "APPROVE", "#1a7f37") + button("Reject", "REJECT", "#b42318")
    else:
        return ""

    return ('<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5">'
            + text
            + '<p style="margin-top:18px">' + buttons
            + '</p><p style="color:#666666;font-size:12px">Approval '
            + htmllib.escape(str(code)) + '</p></div>')


def _whole(value, default: int, minimum: int = 0) -> int:
    """A whole number from node settings, or the default when it is not a number."""
    try:
        return max(minimum, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return default
