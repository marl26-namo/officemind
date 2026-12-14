"""Workers say they are alive, and a run that passes its limit stops.

These are the two parts of the Activepieces worker model that the monitoring
screen needs: a heartbeat per worker, and one time limit per run.
"""
import tempfile
import time
import unittest
from pathlib import Path

from app.automation.runtime import ExecutionManager, ExecutionStore, wait_for


class WorkerHealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "executions.db"
        self.store = ExecutionStore(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_a_worker_is_online_after_it_registers(self):
        self.store.register_worker("worker-1")
        workers = self.store.workers()
        self.assertEqual(len(workers), 1)
        self.assertTrue(workers[0]["online"])
        self.assertEqual(workers[0]["status"], "online")

    def test_a_stopped_worker_is_offline(self):
        self.store.register_worker("worker-1")
        self.store.retire_worker("worker-1")
        self.assertFalse(self.store.workers()[0]["online"])

    def test_a_worker_with_an_old_beat_is_offline(self):
        self.store.register_worker("worker-1")
        with self.store._lock:                 # a beat from ten minutes ago
            self.store._conn.execute(
                "UPDATE workers SET last_beat='2020-01-01T00:00:00+00:00' WHERE name=?",
                ("worker-1",))
            self.store._conn.commit()
        self.assertFalse(self.store.workers()[0]["online"])


class RunTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "executions.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_run_that_passes_its_limit_is_stopped(self):
        def slow_runner(job, on_step, should_stop):
            while not should_stop():
                time.sleep(0.02)
            return {"status": "success", "steps": []}

        manager = ExecutionManager(db_path=self.path, workers=1, poll=0.01,
                                   timeout=0.2, runner=slow_runner).start()
        try:
            run_id = manager.enqueue({"id": "wf", "name": "Slow", "nodes": []})
            record = wait_for(manager.store, run_id, timeout=5)
        finally:
            manager.close()
        self.assertEqual(record["status"], "timeout")
        self.assertIn("second limit", record["error"])

    def test_a_worker_registers_and_leaves_a_trace(self):
        manager = ExecutionManager(db_path=self.path, workers=2, poll=0.01).start()
        try:
            deadline = time.time() + 5
            while time.time() < deadline and len(manager.worker_status()) < 2:
                time.sleep(0.02)
            names = [w["name"] for w in manager.worker_status()]
            self.assertEqual(names, ["worker-1", "worker-2"])
            self.assertTrue(all(w["online"] for w in manager.worker_status()))
            manager.stop()
            self.assertTrue(all(not w["online"] for w in manager.worker_status()))
        finally:
            manager.close()


if __name__ == "__main__":
    unittest.main()
