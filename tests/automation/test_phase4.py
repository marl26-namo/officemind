"""Tests for Phase 4: loops, branches, merge, error branch, sub-workflows, expressions."""
import tempfile
import unittest
from pathlib import Path

from app.automation import WorkflowExecutor
from app.automation.engine.expressions import resolve


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


def flow(nodes, edges, flow_id="wf_p4"):
    return {"id": flow_id, "name": "Phase 4", "nodes": nodes, "edges": edges,
            "links": {"agent_id": ""}}


def start(sample=None):
    return {"id": "start", "type": "manual", "name": "Start", "trigger": True, "x": -400,
            "config": {"sample": sample or []}}


def code(node_id, source, name="Code"):
    return {"id": node_id, "type": "code", "name": name,
            "config": {"language": "Python", "source": source}}


def loop(node_id="loop", source="{{rows}}", save_as="items"):
    return {"id": node_id, "type": "loop", "name": "Loop",
            "config": {"source": source, "item_name": "item", "operations": [],
                       "limit": 1000, "save_as": save_as}}


class LoopTests(unittest.TestCase):
    def test_one_body_run_for_every_item(self):
        nodes = [start(), loop(),
                 code("send", "return {'sent': items['item']['email']}"),
                 code("done", "return {'count': len(items['items'])}")]
        edges = [edge("start", "loop"), edge("loop", "send", 0), edge("loop", "done", 1)]
        result = WorkflowExecutor(flow(nodes, edges)).run(
            {"rows": [{"email": "a@x"}, {"email": "b@x"}]})
        self.assertEqual(result["status"], "success")
        sent = [s for s in result["steps"] if s["node_id"] == "send"]
        self.assertEqual(len(sent), 2)
        self.assertEqual([s["output"]["sent"] for s in sent], ["a@x", "b@x"])
        done = [s for s in result["steps"] if s["node_id"] == "done"]
        self.assertEqual(done[-1]["output"]["count"], 2)

    def test_an_empty_list_runs_only_the_done_port(self):
        nodes = [start(), loop(), code("send", "return {}"),
                 code("done", "return {'count': len(items['items'])}")]
        edges = [edge("start", "loop"), edge("loop", "send", 0), edge("loop", "done", 1)]
        result = WorkflowExecutor(flow(nodes, edges)).run({"rows": []})
        self.assertEqual(result["status"], "success")
        self.assertFalse([s for s in result["steps"] if s["node_id"] == "send"])
        self.assertEqual(result["steps"][-1]["output"]["count"], 0)


class BranchTests(unittest.TestCase):
    def test_two_branches_meet_at_a_merge(self):
        nodes = [start(),
                 {"id": "check", "type": "if", "name": "Big?",
                  "config": {"combine": "AND", "rules": [
                      {"left": "{{amount}}", "op": "greater than", "right": "10"}]}},
                 code("yes", "return {'side': 'yes'}"),
                 code("no", "return {'side': 'no'}"),
                 {"id": "join", "type": "merge", "name": "Join",
                  "config": {"mode": "Merge fields", "source": "", "save_as": "joined"}}]
        edges = [edge("start", "check"), edge("check", "yes", 0), edge("check", "no", 1),
                 edge("yes", "join"), edge("no", "join")]
        result = WorkflowExecutor(flow(nodes, edges)).run({"amount": 50})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["node_status"]["no"], "not_run")
        self.assertEqual(result["steps"][-1]["output"]["joined"]["side"], "yes")

    def test_an_error_branch_routes_the_failure(self):
        nodes = [start(), code("boom", "raise ValueError('bad')"),
                 code("recover", "return {'recovered': True}"),
                 code("after", "return {}")]
        edges = [edge("start", "boom"), edge("boom", "after", 0),
                 edge("boom", "recover", 1)]
        nodes[1]["config"]["on_error"] = "branch"
        result = WorkflowExecutor(flow(nodes, edges)).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["node_status"]["recover"], "success")
        self.assertEqual(result["node_status"]["after"], "not_run")
        self.assertEqual(result["handled_errors"], 1)


class ExpressionTests(unittest.TestCase):
    def test_expressions_read_the_run_data(self):
        data = {"customer": {"name": "Ada"}, "vars": {"total": 7},
                "Get rows": {"id": 42}, "item": {"email": "a@x"}}
        self.assertEqual(resolve("{{customer.name}}", data), "Ada")
        self.assertEqual(resolve("{{$json.customer.name}}", data), "Ada")
        self.assertEqual(resolve("{{$vars.total}}", data), 7)
        self.assertEqual(resolve("{{$node[\"Get rows\"].id}}", data), 42)
        self.assertEqual(resolve("{{$item.email}}", data), "a@x")
        self.assertEqual(resolve("Hi {{customer.name}}!", data), "Hi Ada!")
        self.assertEqual(resolve("{{missing.value}}", data), "")

    def test_a_whole_expression_keeps_its_type(self):
        self.assertEqual(resolve("{{$vars.total}}", {"vars": {"total": 7}}), 7)


class SubWorkflowTests(unittest.TestCase):
    def test_a_child_workflow_runs_and_returns_its_record(self):
        class Workspace:
            def flow_stems(self):
                return ["child"]

            def load_flow(self, stem):
                return flow([start(), code("child_step", "return {'answer': 42}")],
                            [edge("start", "child_step")], flow_id="wf_child")

        nodes = [start(),
                 {"id": "sub", "type": "sub_workflow", "name": "Child",
                  "config": {"flow_id": "wf_child", "save_as": "child"}}]
        result = WorkflowExecutor(flow(nodes, [edge("start", "sub")]),
                                  workspace=Workspace()).run()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["steps"][-1]["output"]["child"]["status"], "success")

    def test_a_missing_child_is_a_clear_error(self):
        class Workspace:
            def flow_stems(self):
                return []

        nodes = [start(),
                 {"id": "sub", "type": "sub_workflow", "name": "Child",
                  "config": {"flow_id": "nope", "save_as": "child"}}]
        result = WorkflowExecutor(flow(nodes, [edge("start", "sub")]),
                                  workspace=Workspace()).run()
        self.assertEqual(result["status"], "error")
        self.assertIn("no workflow", result["error"])


class WaitTests(unittest.TestCase):
    def test_wait_until_is_a_dry_run(self):
        nodes = [start(), {"id": "wait", "type": "wait", "name": "Wait",
                           "config": {"seconds": 5, "until": "2030-01-01T09:00"}}]
        result = WorkflowExecutor(flow(nodes, [edge("start", "wait")])).run()
        self.assertEqual(result["status"], "success")
        self.assertIn("would wait until", result["steps"][-1]["note"])


if __name__ == "__main__":
    unittest.main()
