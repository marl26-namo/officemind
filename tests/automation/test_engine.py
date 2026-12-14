"""Tests for the Phase 1 workflow engine (graph, validation, execution, runs)."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.automation import (ExecutionContext, Graph, GraphError, NodeResult, NodeRegistry,
                            RunManager, WorkflowError, WorkflowExecutor, WorkflowScheduler,
                            validate, validate_or_raise)
from app.automation.executions.execution_logger import ExecutionLogger
from app.automation.executions.step_manager import StepManager
from app.automation.nodes.base import BaseNode
from app.services.executor import Response


def start_node(sample=None, node_id="start"):
    return {"id": node_id, "type": "manual", "name": "Start", "trigger": True, "x": -400,
            "config": {"sample": sample or []}}


def task(node_id, name="Step", instruction="Do the work"):
    return {"id": node_id, "type": "task", "name": name,
            "config": {"instruction": instruction}}


def code(node_id, source, name="Code"):
    return {"id": node_id, "type": "code", "name": name,
            "config": {"language": "Python", "source": source}}


def flow(nodes, edges, flow_id="wf_test"):
    return {"id": flow_id, "name": "Test", "nodes": nodes, "edges": edges,
            "links": {"agent_id": ""}}


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


class GraphTests(unittest.TestCase):
    def test_order_puts_each_node_after_its_inputs(self):
        graph = Graph([{"id": "c"}, {"id": "a"}, {"id": "b"}],
                      [edge("a", "b"), edge("b", "c")])
        self.assertEqual(graph.topological_order(), ["a", "b", "c"])
        self.assertEqual(graph.entry_nodes(), ["a"])
        self.assertEqual(graph.successors("a"), [(0, "b")])

    def test_a_loop_is_refused(self):
        graph = Graph([{"id": "a"}, {"id": "b"}], [edge("a", "b"), edge("b", "a")])
        with self.assertRaises(GraphError):
            graph.topological_order()

    def test_unreachable_nodes_are_reported(self):
        graph = Graph([{"id": "a"}, {"id": "b"}, {"id": "island"}],
                      [edge("a", "b")])
        self.assertEqual(graph.unreachable_from("a"), ["island"])


class ValidationTests(unittest.TestCase):
    def test_a_workflow_without_nodes_is_an_error(self):
        issues = validate({"nodes": [], "edges": []})
        self.assertEqual(issues[0].code, "no_nodes")
        with self.assertRaises(WorkflowError):
            validate_or_raise({"nodes": [], "edges": []})

    def test_a_connection_to_a_missing_node_is_an_error(self):
        issues = validate(flow([start_node()], [edge("start", "ghost")]))
        self.assertTrue(any(i.code == "bad_graph" and i.is_error for i in issues))

    def test_a_loop_stops_before_the_run(self):
        issues = validate(flow([start_node(), task("a")], [edge("start", "a"),
                                                          edge("a", "a")]))
        self.assertTrue(any(i.code == "bad_graph" for i in issues))
        with self.assertRaises(WorkflowError):
            WorkflowExecutor(flow([start_node(), task("a")], [edge("start", "a"),
                                                              edge("a", "a")]))

    def test_a_missing_setting_is_a_warning_not_an_error(self):
        issues = validate(flow([start_node(), task("a", instruction="")],
                               [edge("start", "a")]))
        self.assertFalse(any(i.is_error for i in issues))
        self.assertTrue(any(i.code == "node_config" and i.node_id == "a" for i in issues))

    def test_a_step_without_a_trigger_still_runs(self):
        issues = validate(flow([task("a", instruction="Go")], []))
        self.assertFalse(any(i.is_error for i in issues))
        self.assertTrue(any(i.code == "no_trigger" for i in issues))


class ExecutorTests(unittest.TestCase):
    def test_linear_run_has_a_status_and_output_for_every_node(self):
        nodes = [start_node([{"key": "amount", "value": "7000"}]), task("a"),
                 code("b", "return {'total': int(items['amount']) * 2}")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "a"), edge("a", "b")])).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual([s["node_id"] for s in result["steps"]], ["start", "a", "b"])
        self.assertEqual(result["steps"][2]["output"], {"total": 14000})
        self.assertEqual(result["node_status"], {"start": "success", "a": "success", "b": "success"})
        self.assertEqual(result["steps"][0]["type"], "manual")
        self.assertIn("input", result["steps"][0])

    def test_a_condition_follows_only_its_branch(self):
        nodes = [start_node([{"key": "amount", "value": "10"}]),
                 {"id": "check", "type": "if", "name": "Big?",
                  "config": {"combine": "AND", "rules": [
                      {"left": "{{amount}}", "op": "greater than", "right": "5000"}]}},
                 task("yes", "Big amount"), task("no", "Small amount")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "check"),
                                               edge("check", "yes", 0),
                                               edge("check", "no", 1)])).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["node_status"]["no"], "success")
        self.assertEqual(result["node_status"]["yes"], "not_run")

    def test_two_branches_join_and_both_outputs_are_visible(self):
        nodes = [start_node(),
                 {"id": "a", "type": "task", "name": "A",
                  "config": {"instruction": "One", "save_as": "x"}},
                 {"id": "b", "type": "task", "name": "B",
                  "config": {"instruction": "Two", "save_as": "y"}},
                 code("join", "return {'both': items.get('x') + ' ' + items.get('y')}")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "a"), edge("start", "b"),
                                               edge("a", "join"), edge("b", "join")])).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["steps"][-1]["output"], {"both": "One Two"})

    def test_an_error_stops_the_run_and_marks_the_rest(self):
        nodes = [start_node(), code("boom", "raise ValueError('no data')"), task("later")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "boom"),
                                               edge("boom", "later")])).run()
        self.assertEqual(result["status"], "error")
        self.assertIn("no data", result["error"])
        self.assertEqual(result["node_status"]["later"], "not_run")

    def test_stop_ends_the_run_after_the_current_step(self):
        seen = []
        executor = WorkflowExecutor(
            flow([start_node(), task("a"), task("b")],
                 [edge("start", "a"), edge("a", "b")]),
            on_step=lambda s: seen.append(s))
        executor.on_step = lambda s: (seen.append(s), executor.stop())
        result = executor.run()
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["node_status"]["start"], "success")
        self.assertEqual(result["node_status"]["a"], "stopped")

    def test_an_approval_pauses_only_its_branch(self):
        class Approvals:
            def create(self, **kw):
                return {"id": "ap_1", "flow": kw.get("flow_name", ""), "status": "pending"}

            def save(self, record):
                pass

        nodes = [start_node(),
                 {"id": "ok", "type": "approval", "name": "Approve",
                  "config": {"approvers": [], "notify_via": "In app"}},
                 task("after")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "ok"), edge("ok", "after")]),
                                  dry_run=False, approvals=Approvals()).run()
        self.assertEqual(result["status"], "waiting")
        self.assertEqual(result["node_status"]["after"], "not_run")

    def test_http_node_dry_run_and_live_error(self):
        endpoint = {"id": "e", "name": "Call", "method": "GET", "url": "https://api.x/a",
                    "auth": {"mode": "None"}, "query": [], "headers": [], "body": [],
                    "body_mode": "None", "raw": "", "timeout": 30, "retries": 0,
                    "success_codes": "200-299", "save_as": "answer"}
        nodes = [start_node(), {"id": "h", "type": "http", "name": "Call",
                                "config": endpoint}]
        graph = flow(nodes, [edge("start", "h")])
        dry = WorkflowExecutor(graph).run()
        self.assertEqual(dry["status"], "success")
        self.assertIn("Dry run", dry["steps"][1]["note"])
        live = WorkflowExecutor(graph, dry_run=False,
                                transport=lambda req: Response(500, "x")).run()
        self.assertEqual(live["status"], "error")
        self.assertIn("HTTP 500", live["error"])

    def test_a_code_step_cannot_use_an_unapproved_name(self):
        nodes = [start_node(), code("c", "open('x', 'w')")]
        result = WorkflowExecutor(flow(nodes, [edge("start", "c")])).run()
        self.assertEqual(result["status"], "error")

    def test_a_new_node_kind_needs_no_engine_change(self):
        class UpperNode(BaseNode):
            type = "upper"

            def execute(self, node, config, context, runtime):
                return NodeResult(output={"text": str(context.get("text")).upper()})

        registry = NodeRegistry()
        registry.register(UpperNode)
        nodes = [start_node([{"key": "text", "value": "hello"}]),
                 {"id": "u", "type": "upper", "name": "Upper", "config": {}}]
        result = WorkflowExecutor(flow(nodes, [edge("start", "u")]),
                                  registry=registry, validate=False).run()
        self.assertEqual(result["steps"][1]["output"], {"text": "HELLO"})


class RunManagerTests(unittest.TestCase):
    class Store:
        def __init__(self):
            self.saved = []

        def start(self, flow, mode):
            return {"id": "run_1", "flow_id": flow["id"], "mode": mode, "status": "running"}

        def save(self, record):
            self.saved.append(record)
            return record

    def test_a_run_is_saved_with_its_steps(self):
        store, manager = self.Store(), None
        manager = RunManager(store)
        handle = manager.start(flow([start_node(), task("a")], [edge("start", "a")]))
        self.assertEqual(handle.status, "success")
        self.assertEqual(store.saved[0]["status"], "success")
        self.assertEqual(len(store.saved[0]["steps"]), 2)
        self.assertEqual(manager.cancel("run_1"), False)

    def test_a_background_run_finishes(self):
        manager = RunManager()
        handle = manager.start(flow([start_node(), task("a")], [edge("start", "a")]),
                               background=True)
        self.assertTrue(handle.wait(5))
        self.assertEqual(handle.status, "success")
        self.assertEqual(manager.active(), [])

    def test_a_broken_workflow_is_reported_not_raised(self):
        manager = RunManager()
        handle = manager.start({"id": "wf", "nodes": [], "edges": []})
        self.assertEqual(handle.status, "error")
        self.assertIn("no steps", handle.error)


class SchedulerTests(unittest.TestCase):
    def scheduled(self, config):
        node = {"id": "s", "type": "schedule", "name": "Clock", "trigger": True,
                "config": config}
        return flow([node, task("a")], [edge("s", "a")])

    def test_each_minute_starts_a_run_once(self):
        ran = []
        scheduler = WorkflowScheduler(ran.append, is_running=lambda flow_id: False)
        graph = self.scheduled({"mode": "Every N minutes", "every": 5})
        moment = datetime(2026, 12, 11, 8, 10)
        self.assertEqual(len(scheduler.tick([graph], moment)), 1)
        self.assertEqual(len(ran), 1)
        self.assertEqual(scheduler.tick([graph], moment), [])
        self.assertEqual(len(scheduler.tick([graph], datetime(2026, 12, 11, 8, 15))), 1)
        self.assertEqual(len(ran), 2)

    def test_a_running_workflow_is_not_started_again(self):
        ran = []
        scheduler = WorkflowScheduler(ran.append, is_running=lambda flow_id: True)
        graph = self.scheduled({"mode": "Every N minutes", "every": 5})
        result = scheduler.tick([graph], datetime(2026, 12, 11, 8, 10))
        self.assertFalse(result[0]["started"])
        self.assertEqual(ran, [])


class LoggingTests(unittest.TestCase):
    def test_steps_counts_and_json_lines(self):
        steps = StepManager()
        seen = []
        steps.add_listener(seen.append)
        steps.record({"node_id": "a", "status": "success", "duration_ms": 5})
        steps.record({"node_id": "b", "status": "error", "duration_ms": 7})
        self.assertEqual(steps.counts()["success"], 1)
        self.assertEqual(steps.statuses(), {"a": "success", "b": "error"})
        self.assertEqual(len(seen), 2)

        folder = Path(tempfile.mkdtemp())
        logger = ExecutionLogger("run_9", folder / "run_9.jsonl")
        logger.step({"node_id": "a", "status": "success", "note": "ok"})
        logger.finish({"status": "success", "steps": []})
        lines = (folder / "run_9.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn('"event": "finished"', lines[1])


class ContextTests(unittest.TestCase):
    def test_tokens_are_filled_from_the_data(self):
        context = ExecutionContext({"customer": {"name": "Ada"}, "amount": 5})
        self.assertEqual(context.render("Hi {{customer.name}}"), "Hi Ada")
        self.assertEqual(context.get("amount"), 5)
        self.assertIsNone(context.get("missing"))
        child = context.child({"total": 10}, node_id="n")
        self.assertEqual(child.get("total"), 10)
        self.assertEqual(context.get("total"), None)

    def test_merge_prefers_the_later_branch(self):
        merged = ExecutionContext.merge([ExecutionContext({"a": 1, "b": 2}),
                                         ExecutionContext({"b": 3})])
        self.assertEqual(merged, {"a": 1, "b": 3})


if __name__ == "__main__":
    unittest.main()
