"""Runs a workflow: walks the graph from its trigger and performs each step.

* HTTP Request and integration nodes build real requests from their settings
  (method, URL, auth, query, headers, body) and send them through ``transport``.
* ``dry_run=True`` (the default) sends nothing; each request is described and answered with
  an empty ``{"dry_run": true}`` result, so a flow can be tested safely.
* If nodes follow the true/false branch; approval nodes create a request in ``approvals/`` and
  pause that branch; agents pass data through and note which owner they act for.
* Code and database nodes are reported as skipped for now.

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
    request = urllib.request.Request(req["url"], data=raw, method=req["method"], headers=req["headers"])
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
                 connections=None, custom_lookup: Callable[[str], dict | None] | None = None):
        self.connections, self.custom_lookup = connections, custom_lookup
        self.flow, self.transport, self.dry_run = flow, transport, dry_run
        self.approvals, self.run_id = approvals, run_id
        self.on_step, self.should_stop = on_step or (lambda s: None), should_stop
        self.nodes = {n["id"]: n for n in flow["nodes"]}
        self.out: dict[str, list[tuple[int, str]]] = {}
        for e in flow["edges"]:
            self.out.setdefault(e["from"], []).append((int(e.get("port", 0)), e["to"]))

    def run(self, initial: dict | None = None) -> dict:
        started = time.time()
        steps, status = [], "success"
        triggers = [n for n in self.flow["nodes"] if n.get("trigger")] or \
                   [n for n in self.flow["nodes"] if not any(e["to"] == n["id"] for e in self.flow["edges"])]
        context = dict(initial or {})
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

    def _do_agent(self, node, cfg, ctx, step):
        owner = nc.owner_of(cfg.get("agent_id", ""))
        step["note"] = f"Acting for {owner['name']}" if owner else "No agent chosen"
        routines = cfg.get("routines") or []
        step["context"] = {**ctx, "owner": owner.get("name", ""), "routines": routines}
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

    def _do_if(self, node, cfg, ctx, step):
        result = evaluate(cfg, ctx)
        step["port"], step["note"] = (0 if result else 1), "true" if result else "false"

    def _do_approval(self, node, cfg, ctx, step):
        if self.approvals is None or self.dry_run:
            step["note"] = "Dry run: approval request not created."
            return
        record = self.approvals.create(flow_id=self.flow["id"], flow_name=self.flow.get("name", ""),
                                       run_id=self.run_id, node_id=node["id"], config=cfg, context=ctx)
        step["status"], step["note"] = "waiting", f"Waiting for approval {record['id']}"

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
