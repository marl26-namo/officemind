"""Run a workflow, node by node, in a safe order.

The run follows one clear plan:

1. check the workflow (validator);
2. sort the nodes so each one comes after the nodes that feed it;
3. give every node its input, run it, keep its output and its status;
4. stop the whole run on the first error, or pause only that branch on an approval;
5. return a run record with a status for every node.

A node never gets the same input twice: a join waits for its branches because the
order guarantees they have run. A loop is refused before the run starts.

Plain Python, no Qt. A UI can pass ``on_step`` to follow the run, and ``should_stop``
(or ``stop()``) to end it early.
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from ...services import node_config as nc
from ...services.datastore import now_iso
from ...services.runs import mask
from ..nodes.base import BaseNode, NodeResult
from ..nodes.registry import NodeRegistry, default_registry
from .context import ExecutionContext
from .graph import Graph
from .validator import validate_or_raise


def _log_safe(value):
    """A value that can be stored in a run record (text for anything unusual)."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _log_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_log_safe(v) for v in value]
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


class Runtime:
    """The services one run uses: mail, files, connections, approvals, the AI agent."""

    def __init__(self, *, flow: dict, dry_run: bool = True, run_id: str = "",
                 transport: Callable[[dict], object] | None = None, approvals=None,
                 connections=None, custom_lookup: Callable[[str], dict | None] | None = None,
                 mail=None, mail_send=None, mail_fetch=None, workspace=None,
                 agent_runner=None, subflow_depth: int = 0):
        self.flow, self.dry_run, self.run_id = flow, dry_run, run_id
        self.transport, self.approvals = transport, approvals
        self.connections, self.custom_lookup = connections, custom_lookup
        self.mail, self.mail_send, self.mail_fetch = mail, mail_send, mail_fetch
        self.workspace, self.agent_runner = workspace, agent_runner
        self.subflow_depth = int(subflow_depth or 0)
        self._legacy = None

    def services(self) -> dict:
        """The settings a child run (a sub-workflow) needs."""
        return {"transport": self.transport, "approvals": self.approvals,
                "connections": self.connections, "custom_lookup": self.custom_lookup,
                "mail": self.mail, "mail_send": self.mail_send,
                "mail_fetch": self.mail_fetch, "workspace": self.workspace,
                "agent_runner": self.agent_runner,
                "subflow_depth": self.subflow_depth}

    def legacy(self):
        """The existing executor, which holds the tested behaviour of each node kind."""
        if self._legacy is None:
            from ...services.executor import Executor, urllib_transport
            self._legacy = Executor(
                self.flow, transport=self.transport or urllib_transport, dry_run=self.dry_run,
                approvals=self.approvals, run_id=self.run_id, should_stop=lambda: False,
                connections=self.connections, custom_lookup=self.custom_lookup,
                mail=self.mail, mail_send=self.mail_send, mail_fetch=self.mail_fetch,
                workspace=self.workspace, agent_runner=self.agent_runner)
        return self._legacy

    @property
    def created_documents(self) -> list[str]:
        """Files made by this run, so a later email can attach them."""
        return self.legacy().created_documents


class WorkflowExecutor:
    """Executes one workflow and returns one run record."""

    def __init__(self, flow: dict, *, registry: NodeRegistry | None = None,
                 dry_run: bool = True, run_id: str = "", on_step: Callable[[dict], None] | None = None,
                 should_stop: Callable[[], bool] | None = None, validate: bool = True,
                 max_steps: int = 500, trigger: str = "", **services):
        self.flow = flow if isinstance(flow, dict) else {}
        self.registry = registry or default_registry()
        # Validation comes first, so a broken workflow gives one clear message.
        self.issues = validate_or_raise(self.flow, self.registry) if validate else []
        self.graph = Graph(self.flow.get("nodes") or [], self.flow.get("edges") or [])
        self.flow.setdefault("links", {})
        self.flow["links"].setdefault("agent_id", "")
        self.run_id = run_id
        self.dry_run = dry_run
        self.max_steps = max(1, int(max_steps))
        self.trigger = trigger
        self.on_step = on_step
        self.should_stop = should_stop
        self._stop = threading.Event()
        self.runtime = Runtime(flow=self.flow, dry_run=dry_run, run_id=run_id, **services)

    # -- control
    def stop(self) -> None:
        """Ask the run to stop after the step that is running now."""
        self._stop.set()

    def _stopped(self) -> bool:
        return self._stop.is_set() or bool(self.should_stop and self.should_stop())

    # -- run
    def run(self, initial: dict | None = None, *, start: str = "", start_port: int | None = 0) -> dict:
        """Walk the workflow with a queue of activations.

        A node can run more than once: a loop makes one child scope per item, and the
        steps after the loop run in each scope. A join waits until every connection
        into it is either delivered or closed, so two branches meet correctly. A
        branch that did not run closes its connections, and the nodes after it stay
        ``not_run``.
        """
        started, started_at = time.time(), now_iso()
        base = ExecutionContext(initial or {}, run_id=self.run_id,
                                flow_id=str(self.flow.get("id") or ""))
        node_status: dict[str, str] = {node_id: "not_run" for node_id in self.graph.ids}
        steps: list[dict] = []
        queue: deque = deque()
        pending: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
        waiting: dict[str, set] = defaultdict(set)
        active: dict[str, int] = defaultdict(int)
        closed: set[tuple[str, str]] = set()
        visits: dict[tuple[str, str], int] = defaultdict(int)
        last_context: dict[str, ExecutionContext] = {}
        loops: dict[str, dict] = {}
        child_loop: dict[str, str] = {}
        pending_loops: dict[str, int] = defaultdict(int)
        edge_key = {id(e): str(e.get("id") or f"e{i}")
                    for i, e in enumerate(self.graph.edges)}
        run_status, error, handled_errors = "success", "", 0
        stopped = False
        executed = 0

        def ready(node_id: str, scope: str) -> bool:
            for edge in self.graph.incoming[node_id]:
                key = edge_key[id(edge)]
                if key in pending[node_id][scope] or (key, scope) in closed:
                    continue
                return False
            return True

        def enqueue(node_id: str, scope: str, context, key: str = "") -> None:
            active[scope] += 1
            queue.append((node_id, scope, context, key))

        def deliver(edge: dict, context, scope: str) -> None:
            key = edge_key[id(edge)]
            pending[edge["to"]][scope][key] = context
            enqueue(edge["to"], scope, context, key)

        def all_closed(node_id: str, scope: str) -> bool:
            for edge in self.graph.incoming[node_id]:
                key = edge_key[id(edge)]
                if key in pending[node_id][scope]:
                    return False
                if (key, scope) not in closed:
                    return False
            return True

        def close(edge: dict, scope: str, seen: set | None = None) -> None:
            """Close one connection; a node with every input closed is skipped."""
            closed.add((edge_key[id(edge)], scope))
            target = edge["to"]
            seen = seen if seen is not None else set()
            if target in seen or not all_closed(target, scope):
                return
            seen.add(target)
            node_status[target] = "not_run"
            for out in self.graph.outgoing.get(target, []):
                close(out, scope, seen)

        def resolve_waiting(scope: str) -> None:
            for node_id in list(waiting[scope]):
                if ready(node_id, scope):
                    waiting[scope].discard(node_id)
                    enqueue(node_id, scope, None)

        def scope_done(scope: str) -> None:
            """Tell a loop that one child scope has finished."""
            if active[scope] or waiting[scope] or pending_loops[scope]:
                return
            key = child_loop.get(scope)
            if not key or key not in loops:
                return
            record = loops[key]
            record["done"].add(scope)
            record["results"].append(last_context.get(scope))
            if len(record["done"]) < record["total"]:
                return
            parent = record["parent_scope"]
            values = {record["save_as"]: [c.snapshot() if c is not None else {}
                                          for c in record["results"]]}
            context = record["context"].child(values, node_id=record["node_id"])
            for edge in record["done_edges"]:
                deliver(edge, context, parent)
            pending_loops[parent] = max(0, pending_loops[parent] - 1)
            loops.pop(key, None)
            child_loop.pop(scope, None)
            resolve_waiting(parent)
            scope_done(parent)

        if start:
            if start not in self.graph:
                raise ValueError(f"There is no node with id {start}.")
            node_status[start] = "success"
            for edge in self.graph.outgoing.get(start, []):
                if int(edge.get("port", 0)) == int(start_port or 0):
                    deliver(edge, base, "0")
        else:
            first = self.trigger or (self.graph.start_node() or {}).get("id", "")
            if not first:
                raise ValueError("The workflow has no start step.")
            enqueue(first, "0", base)

        while queue:
            if self._stopped():
                stopped = True
                break
            node_id, scope, context, key = queue.popleft()
            active[scope] = max(0, active[scope] - 1)
            if key:
                pending[node_id][scope][key] = context
            if not ready(node_id, scope):
                waiting[scope].add(node_id)
                continue
            incoming = self.graph.incoming[node_id]
            inputs = [pending[node_id][scope][edge_key[id(e)]] for e in incoming
                      if edge_key[id(e)] in pending[node_id][scope]]
            if incoming and not inputs:
                node_status[node_id] = "not_run"          # a branch that did not run
                for edge in self.graph.outgoing.get(node_id, []):
                    close(edge, scope)
                resolve_waiting(scope)
                scope_done(scope)
                continue
            node = self.graph.node(node_id)
            data = ExecutionContext.merge(inputs) if inputs else (context.snapshot()
                                                                  if context else {})
            run_context = ExecutionContext(data, run_id=self.run_id,
                                           flow_id=base.flow_id, node_id=node_id)
            visits[(node_id, scope)] += 1
            if visits[(node_id, scope)] > 1000:
                run_status = "error"
                error = f"'{node.get('name') or node_id}' ran more than 1000 times in one branch."
                break
            instance = self.registry.resolve(str(node.get("type") or ""))
            config = nc.ensure_config(str(node.get("type") or ""), node.get("config"))
            if hasattr(instance, "fan_out"):
                result, step, children = self._fan_out(node, instance, config, run_context)
                executed += 1
                node_status[node_id] = result.status
                steps.append(step)
                self._announce(step)
                if result.status == "error":
                    run_status, error = "error", result.note or f"'{step['name']}' failed."
                    break
                if not children:
                    values = {str(config.get("save_as") or "items"): []}
                    done_context = run_context.child(values, node_id=node_id)
                    for edge in self.graph.outgoing.get(node_id, []):
                        if int(edge.get("port", 0)) == 1:
                            deliver(edge, done_context, scope)
                        else:
                            close(edge, scope)
                    resolve_waiting(scope)
                    scope_done(scope)
                    continue
                loop_key = f"{node_id}@{scope}#{visits[(node_id, scope)]}"
                done_edges = [e for e in self.graph.outgoing.get(node_id, [])
                              if int(e.get("port", 0)) == 1]
                body_edges = [e for e in self.graph.outgoing.get(node_id, [])
                              if int(e.get("port", 0)) == 0]
                loops[loop_key] = {"node_id": node_id, "parent_scope": scope,
                                   "context": run_context, "total": len(children),
                                   "done": set(), "results": [],
                                   "save_as": str(config.get("save_as") or "items"),
                                   "done_edges": done_edges}
                pending_loops[scope] += 1
                for index, child in enumerate(children):
                    child_scope = f"{scope}/{loop_key}:{index}"
                    child_loop[child_scope] = loop_key
                    for edge in body_edges:
                        deliver(edge, child, child_scope)
                    if not body_edges:
                        last_context[child_scope] = child
                        scope_done(child_scope)
                continue
            result, step = self._execute(node, run_context)
            executed += 1
            node_status[node_id] = result.status
            steps.append(step)
            self._announce(step)
            after = self._context_after(run_context, result, node_id)
            last_context[scope] = after
            if result.stop_run:
                run_status = "stopped" if result.status != "error" else "error"
                if result.status == "error":
                    error = result.note or "The workflow stopped with an error."
                break
            if result.status == "error":
                policy = str(config.get("on_error") or "stop")
                if policy == "branch":
                    port = self._error_port(node, config)
                    for edge in self.graph.outgoing.get(node_id, []):
                        if int(edge.get("port", 0)) == port:
                            deliver(edge, after, scope)
                        else:
                            close(edge, scope)
                    handled_errors += 1
                    resolve_waiting(scope)
                    scope_done(scope)
                    continue
                if step.get("handled"):
                    handled_errors += 1
                    for edge in self.graph.outgoing.get(node_id, []):
                        deliver(edge, after, scope)
                    resolve_waiting(scope)
                    scope_done(scope)
                    continue
                run_status, error = "error", result.note or f"'{step['name']}' failed."
                break
            if result.status == "waiting":
                continue                                  # the branch is paused
            for edge in self.graph.outgoing.get(node_id, []):
                if result.port is None or int(edge.get("port", 0)) == int(result.port):
                    deliver(edge, after, scope)
                else:
                    close(edge, scope)
            resolve_waiting(scope)
            scope_done(scope)
            if executed >= self.max_steps:
                run_status = "error"
                error = f"The run stopped after {self.max_steps} steps. The workflow may be too big."
                break

        if stopped or self._stopped():
            run_status = "stopped"
            for node_id, status in node_status.items():
                if status == "not_run":
                    node_status[node_id] = "stopped"
        elif run_status != "error" and any(s == "waiting" for s in node_status.values()):
            run_status = "waiting"

        record = {
            "run_id": self.run_id,
            "flow_id": base.flow_id,
            "status": run_status,
            "steps": steps,
            "node_status": node_status,
            "issues": [i.as_dict() for i in self.issues],
            "started": started_at,
            "finished": now_iso(),
            "duration_ms": int((time.time() - started) * 1000),
        }
        if error:
            record["error"] = error
        if handled_errors:
            record["handled_errors"] = handled_errors
        return record

    # -- helpers
    @staticmethod
    def _error_port(node: dict, config: dict) -> int:
        """The port labelled 'error' on the canvas, or the configured port."""
        try:
            from ...data.integrations import CATALOG
            item = CATALOG.get(str(node.get("type") or ""))
            if item is not None and "error" in item.outputs:
                return item.outputs.index("error")
        except Exception:                     # the catalog must not block a run
            pass
        try:
            return int(config.get("error_port") or 1)
        except (TypeError, ValueError):
            return 1

    def _fan_out(self, node: dict, instance, config: dict, context: ExecutionContext):
        """Run a loop node's split and make one step record for it."""
        started, t0 = now_iso(), time.time()
        try:
            children = instance.fan_out(node, config, context, self.runtime)
            if not isinstance(children, list):
                raise TypeError("The loop did not return a list of items.")
            result = NodeResult(output={"items": len(children)},
                                note=f"One branch for each of {len(children)} item(s).")
        except Exception as exc:                          # noqa: BLE001 - shown on the step
            children = []
            result = NodeResult("error", note=str(exc) or exc.__class__.__name__)
        step = {
            "node_id": node["id"],
            "type": str(node.get("type") or ""),
            "name": node.get("name") or node.get("type") or "Loop",
            "status": result.status,
            "input": mask(_log_safe(context.snapshot())),
            "output": mask(_log_safe(result.output)),
            "port": 0,
            "note": result.note,
            "requests": [],
            "started": started,
            "duration_ms": int((time.time() - t0) * 1000),
            "attempts": 1,
        }
        return result, step, children

    def _execute(self, node: dict, context: ExecutionContext) -> tuple[NodeResult, dict]:
        node_type = str(node.get("type") or "")
        config = nc.ensure_config(node_type, node.get("config"))
        instance: BaseNode = self.registry.resolve(node_type)
        started, t0 = now_iso(), time.time()
        try:
            retries = max(0, min(5, int(str(config.get("retries") or 0).strip() or 0)))
        except (TypeError, ValueError):
            retries = 0
        result = None
        attempt = 0
        for attempt in range(retries + 1):
            try:
                result = instance.execute(node, config, context, self.runtime)
                if not isinstance(result, NodeResult):
                    raise TypeError(f"The node returned {type(result).__name__}, not a NodeResult.")
            except Exception as exc:                          # noqa: BLE001 - shown on the step
                result = NodeResult("error", note=str(exc) or exc.__class__.__name__)
            if result.status != "error" or attempt >= retries:
                break
        handled = False
        if result.status == "error" and str(config.get("on_error") or "stop") == "continue":
            # The step failed, but the person asked the run to go on with fallback data.
            fallback = self._fallback(config, context)
            result = NodeResult("error", output=fallback,
                                note=(result.note + " The run continued with fallback data.").strip(),
                                requests=result.requests, stop_run=result.stop_run)
            handled = True
        step = {
            "node_id": node["id"],
            "type": node_type,
            "name": node.get("name") or node_type,
            "status": result.status,
            "input": mask(_log_safe(context.snapshot())),
            "output": mask(_log_safe(result.output)),
            "port": result.port,
            "note": result.note,
            "requests": mask(_log_safe(result.requests)),
            "started": started,
            "duration_ms": int((time.time() - t0) * 1000),
            "attempts": attempt + 1,
        }
        if handled:
            step["handled"] = True
            step["on_error"] = "continue"
        return result, step

    @staticmethod
    def _fallback(config: dict, context: ExecutionContext) -> dict:
        """The fallback values a node gives the steps after it when it fails."""
        output: dict = {}
        for row in config.get("fallback") or []:
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            text = context.render(str(row.get("value") or "")).strip()
            try:
                output[name] = json.loads(text) if text[:1] in ("{", "[") else text
            except ValueError:
                output[name] = text
        return output

    def test_node(self, node_id: str, initial: dict | None = None) -> dict:
        """Run one node with sample data and return its step record.

        Nothing is saved and no other node runs. The run settings still apply, so a
        test never sends a request or writes a file unless it is a live run.
        """
        if node_id not in self.graph:
            raise ValueError(f"There is no node with id {node_id}.")
        context = ExecutionContext(initial or {}, run_id=self.run_id,
                                   flow_id=str(self.flow.get("id") or ""), node_id=node_id)
        _result, step = self._execute(self.graph.node(node_id), context)
        return step

    def _context_after(self, context: ExecutionContext, result: NodeResult,
                       node_id: str) -> ExecutionContext:
        """The context the next nodes see: this node's data plus its own output."""
        data: dict = {}
        if isinstance(result.output, dict):
            data.update(result.output)
        data[node_id] = _log_safe(result.output)
        return context.child(data, node_id=node_id)

    def _announce(self, step: dict) -> None:
        if self.on_step is None:
            return
        try:
            self.on_step(step)
        except Exception:                                     # a listener must not stop the run
            pass
