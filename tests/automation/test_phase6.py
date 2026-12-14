"""Tests for Phase 6: readable errors, execution history, retry and stop."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from app.automation.monitoring import ExecutionHistory, errors, test_node
from app.automation.runtime import ExecutionManager
from app.services.runs import RunStore


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


def flow(first_source="return {'ok': True}", second=True):
    nodes = [
        {"id": "start", "type": "manual", "name": "Start", "trigger": True,
         "config": {"sample": []}},
        {"id": "first", "type": "code", "name": "First",
         "config": {"language": "Python", "source": first_source}},
    ]
    edges = [edge("start", "first")]
    if second:
        nodes.append({"id": "second", "type": "code", "name": "Second",
                      "config": {"language": "Python", "source": "return 2"}})
        edges.append(edge("first", "second"))
    return {"id": "wf_monitor", "name": "Monitored", "nodes": nodes, "edges": edges,
            "links": {"agent_id": ""}}


GMAIL_403 = ('{"response": {"status": 403, "body": {"error": {'
             '"code": 403, "message": "Request had insufficient authentication scopes.",'
             '"status": "PERMISSION_DENIED", "errors": [{"reason": "insufficientPermissions",'
             '"domain": "global"}]}}}}')


class ErrorTests(unittest.TestCase):
    def test_a_nested_gmail_error_becomes_a_short_sentence(self):
        found = errors.explain(GMAIL_403)
        self.assertEqual(found["title"], "Permission denied")
        self.assertEqual(found["code"], "403")
        self.assertIn("insufficient authentication scopes", found["message"])
        self.assertIn("reconnect", found["hint"])

    def test_a_quota_error_says_too_many_requests(self):
        text = ('{"response": {"status": 429, "body": {"error": {'
                '"code": 429, "status": "RESOURCE_EXHAUSTED",'
                '"message": "Quota exceeded for Read requests."}}}}')
        found = errors.explain(text)
        self.assertEqual(found["title"], "Too many requests")
        self.assertIn("Wait", found["hint"])

    def test_a_connection_problem_is_named(self):
        self.assertEqual(errors.explain("Connection timed out")["title"],
                         "The service could not be reached")
        self.assertEqual(errors.explain("invalid_grant: token expired")["title"],
                         "Sign-in failed")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "executions.db"
        self.manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02).start()
        self.history = ExecutionHistory(store=self.manager.store)

    def tearDown(self):
        self.manager.close()
        self.history.close()
        self.folder.cleanup()

    def test_a_failed_run_shows_the_node_and_its_error(self):
        run_id = self.manager.enqueue(flow("raise ValueError('Gmail auth failed')"))
        self.manager.wait(run_id, timeout=10)
        detail = self.history.detail(run_id)
        self.assertEqual(detail["run"]["status"], "error")
        self.assertTrue(any(s["status"] == "error" for s in detail["steps"]))
        self.assertIn("First", [s.get("name") for s in detail["steps"]])
        self.assertTrue(detail["errors"])

    def test_the_history_shows_success_and_failure(self):
        good = self.manager.enqueue(flow())
        bad = self.manager.enqueue(flow("raise RuntimeError('no')"))
        self.manager.wait(good, timeout=10)
        self.manager.wait(bad, timeout=10)
        statuses = {r["id"]: r["status"] for r in self.history.list_runs()}
        self.assertEqual(statuses[good], "success")
        self.assertEqual(statuses[bad], "error")
        self.assertEqual(self.history.stats()["error"], 1)

    def test_an_older_run_file_is_still_listed(self):
        runs = RunStore(None)
        runs.store.put({"id": "run_old", "flow_id": "wf_old", "flow": "Old flow",
                        "mode": "test", "status": "success",
                        "started": "2026-12-10T08:00:00+00:00",
                        "finished": "2026-12-10T08:00:02+00:00", "steps": []})
        history = ExecutionHistory(store=self.manager.store, run_store=runs)
        try:
            ids = [r["id"] for r in history.list_runs()]
            self.assertIn("run_old", ids)
            self.assertEqual(history.detail("run_old")["run"]["duration_ms"], 2000)
        finally:
            history.close()

    def test_a_failed_run_can_be_retried(self):
        run_id = self.manager.enqueue(flow())
        self.manager.wait(run_id, timeout=10)
        again = self.history.retry(run_id, self.manager)
        record = self.manager.wait(again, timeout=10)
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["parent_id"], run_id)
        self.assertEqual(record["mode"], "retry")

    def test_retry_from_the_failed_step_starts_at_that_step(self):
        run_id = self.manager.enqueue(flow("raise ValueError('boom')"))
        self.manager.wait(run_id, timeout=10)
        again = self.history.retry(run_id, self.manager, from_failed_step=True)
        record = self.manager.store.get(again)
        self.assertEqual(record["start_node"], "first")
        self.assertEqual(record["start_port"], 0)
        self.manager.wait(again, timeout=10)

    def test_an_older_run_file_can_be_retried(self):
        runs = RunStore(None)
        record = runs.start(flow(), "test")
        record["status"] = "error"
        runs.save(record)
        history = ExecutionHistory(store=self.manager.store, run_store=runs)
        try:
            again = history.retry(record["id"], self.manager)
        finally:
            history.close()
        self.assertEqual(self.manager.wait(again, timeout=10)["status"], "success")

    def test_environment_variables_reach_a_run(self):
        manager = ExecutionManager(db_path=Path(self.folder.name) / "env.db", workers=1,
                                   poll=0.02, environment={"API_URL": "https://api.test"})
        manager.start()
        try:
            env_flow = flow("return {'url': items.get('env', {}).get('API_URL', '')}",
                            second=False)
            run_id = manager.enqueue(env_flow)
            self.assertEqual(manager.wait(run_id, timeout=10)["status"], "success")
            steps = manager.steps(run_id)
            self.assertEqual(steps[-1]["output"], {"url": "https://api.test"})
        finally:
            manager.close()

    def test_a_queued_run_can_be_stopped(self):
        manager = ExecutionManager(db_path=Path(self.folder.name) / "stop.db")
        history = ExecutionHistory(store=manager.store)
        try:
            run_id = manager.enqueue(flow())
            self.assertTrue(history.stop(run_id, manager))
            self.assertEqual(manager.store.get(run_id)["status"], "cancelled")
        finally:
            manager.close()
            history.close()

    def test_the_logs_have_a_start_a_step_and_an_end(self):
        run_id = self.manager.enqueue(flow())
        self.manager.wait(run_id, timeout=10)
        events = [line["event"] for line in self.history.logs(run_id)]
        self.assertEqual(events[0], "started")
        self.assertIn("step", events)
        self.assertEqual(events[-1], "finished")

    def test_node_times_add_each_visit(self):
        run_id = self.manager.enqueue(flow())
        self.manager.wait(run_id, timeout=10)
        times = self.history.node_times(run_id)
        self.assertIn("first", times)
        self.assertGreaterEqual(times["first"], 0)


class NodeTestTests(unittest.TestCase):
    def test_a_step_can_be_tested_alone(self):
        step = test_node(flow(), "second")
        self.assertEqual(step["status"], "success")
        self.assertEqual(step["output"], 2)

    def test_a_bad_step_test_returns_a_readable_error(self):
        step = test_node(flow("raise ValueError('bad key')"), "first")
        self.assertEqual(step["status"], "error")
        self.assertIn("bad key", step["error_text"])


if __name__ == "__main__":
    unittest.main()
