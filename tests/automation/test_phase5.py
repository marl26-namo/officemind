"""Tests for Phase 5: durable queue, workers, retries, cancellation and recovery."""
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

from app.automation import WorkflowExecutor
from app.automation.runtime import (ExecutionManager, ExecutionStore, TriggerManager,
                                   wait_for)


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


def flow(flow_id="wf_q"):
    return {"id": flow_id, "name": "Queued", "nodes": [
        {"id": "start", "type": "manual", "name": "Start", "trigger": True,
         "config": {"sample": []}},
        {"id": "step", "type": "code", "name": "Step",
         "config": {"language": "Python", "source": "return {'ok': True}"}}],
        "edges": [edge("start", "step")], "links": {"agent_id": ""}}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "executions.db"
        self.store = ExecutionStore(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_a_job_survives_a_new_store(self):
        run_id = self.store.enqueue(flow(), initial={"x": 1})
        self.store.close()
        self.store = ExecutionStore(self.path)
        record = self.store.get(run_id)
        self.assertEqual(record["status"], "queued")
        self.assertEqual(record["initial"], {"x": 1})

    def test_a_claim_is_exclusive(self):
        run_id = self.store.enqueue(flow())
        first = self.store.claim("worker-1")
        second = self.store.claim("worker-2")
        self.assertEqual(first["id"], run_id)
        self.assertIsNone(second)

    def test_a_stale_lease_goes_back_to_the_queue(self):
        run_id = self.store.enqueue(flow())
        self.store.claim("worker-1", lease_seconds=5)
        with self.store._lock:
            self.store._conn.execute(
                "UPDATE executions SET lease_until='2000-01-01T00:00:00+00:00' WHERE id=?",
                (run_id,))
            self.store._conn.commit()
        self.assertEqual(self.store.recover(), 1)
        self.assertEqual(self.store.get(run_id)["status"], "retrying")

    def test_a_scheduled_minute_runs_once(self):
        self.assertTrue(self.store.schedule_once("wf:node:2026-12-11T09:00"))
        self.assertFalse(self.store.schedule_once("wf:node:2026-12-11T09:00"))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "executions.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_worker_runs_a_workflow_and_saves_its_steps(self):
        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02).start()
        try:
            run_id = manager.enqueue(flow())
            record = manager.wait(run_id, timeout=10)
            self.assertEqual(record["status"], "success")
            self.assertEqual([s["node_id"] for s in manager.steps(run_id)],
                             ["start", "step"])
        finally:
            manager.close()

    def test_a_failed_run_is_retried(self):
        seen = []

        def runner(job, on_step, should_stop):
            seen.append(job["attempts"])
            if len(seen) == 1:
                return {"status": "error", "error": "first try failed"}
            return {"status": "success", "steps": []}

        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02,
                                   runner=runner).start()
        try:
            run_id = manager.enqueue(flow(), max_attempts=2)
            record = manager.wait(run_id, timeout=10)
            self.assertEqual(record["status"], "success")
            self.assertEqual(seen, [1, 2])
        finally:
            manager.close()

    def test_a_cancelled_job_does_not_run(self):
        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02)
        run_id = manager.enqueue(flow())
        self.assertTrue(manager.cancel(run_id))
        manager.start()
        try:
            self.assertEqual(manager.status(run_id)["status"], "cancelled")
        finally:
            manager.close()

    def test_a_running_job_stops_when_cancelled(self):
        started = threading.Event()

        def runner(job, on_step, should_stop):
            started.set()
            for _ in range(500):
                if should_stop():
                    return {"status": "stopped", "steps": []}
                time.sleep(0.01)
            return {"status": "success", "steps": []}

        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02,
                                   runner=runner).start()
        try:
            run_id = manager.enqueue(flow())
            self.assertTrue(started.wait(5))
            self.assertTrue(manager.cancel(run_id))
            record = manager.wait(run_id, timeout=10)
            self.assertEqual(record["status"], "stopped")
        finally:
            manager.close()

    def test_two_workers_run_at_the_same_time(self):
        barrier = threading.Barrier(2, timeout=5)

        def runner(job, on_step, should_stop):
            barrier.wait()
            return {"status": "success", "steps": []}

        manager = ExecutionManager(db_path=self.path, workers=2, poll=0.02,
                                   runner=runner).start()
        try:
            first = manager.enqueue(flow("wf_a"))
            second = manager.enqueue(flow("wf_b"))
            self.assertEqual(manager.wait(first, timeout=10)["status"], "success")
            self.assertEqual(manager.wait(second, timeout=10)["status"], "success")
        finally:
            manager.close()

    def test_a_restart_recovers_a_job_from_a_dead_worker(self):
        store = ExecutionStore(self.path)
        run_id = store.enqueue(flow())
        store.claim("dead-worker", lease_seconds=5)
        with store._lock:
            store._conn.execute(
                "UPDATE executions SET lease_until='2000-01-01T00:00:00+00:00' WHERE id=?",
                (run_id,))
            store._conn.commit()
        store.close()
        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.02).start()
        try:
            self.assertEqual(manager.wait(run_id, timeout=10)["status"], "success")
        finally:
            manager.close()


class TriggerTests(unittest.TestCase):
    def test_a_webhook_payload_becomes_the_run_input(self):
        with tempfile.TemporaryDirectory() as folder:
            manager = ExecutionManager(db_path=Path(folder) / "q.db", workers=1,
                                       poll=0.02).start()
            try:
                triggers = TriggerManager(manager)
                run_id = triggers.webhook(flow(), {"order": 7})
                record = manager.wait(run_id, timeout=10)
                self.assertEqual(record["mode"], "webhook")
                self.assertEqual(record["initial"], {"order": 7})
            finally:
                manager.close()

    def test_a_due_schedule_is_queued_once(self):
        with tempfile.TemporaryDirectory() as folder:
            manager = ExecutionManager(db_path=Path(folder) / "q.db", workers=1,
                                       poll=0.02).start()
            try:
                scheduled = flow()
                scheduled["nodes"].append({
                    "id": "clock", "type": "schedule", "name": "Clock",
                    "config": {"mode": "Daily", "times": ["09:00"]}})
                moment = datetime(2026, 12, 11, 9, 0)
                first = manager.tick([scheduled], moment)
                second = manager.tick([scheduled], moment)
                self.assertEqual(len(first), 1)
                self.assertEqual(second, [])
            finally:
                manager.close()


if __name__ == "__main__":
    unittest.main()
