"""The Executions page shows the workers of the queue."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.pages.runs import RunsPage


class FakeAutomation:
    """Only what the page asks a running service for."""

    def __init__(self, workers):
        self._workers = workers

    def listeners(self):
        return []

    def status(self):
        return {"workers_detail": self._workers, "webhooks": {"running": False}}


class WorkerListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def page(self, workers):
        page = RunsPage(None, automation=FakeAutomation(workers))
        self.addCleanup(page.deleteLater)
        return page

    def test_a_live_worker_shows_its_state_and_jobs(self):
        page = self.page([
            {"name": "worker-1", "online": True, "running": 2,
             "last_beat": "2026-12-13T09:30:15+00:00"},
            {"name": "worker-2", "online": False, "running": 0,
             "last_beat": "2026-12-13T09:20:00+00:00"},
        ])
        page._fill_workers()
        self.assertFalse(page.worker_card.isHidden())
        first = page.worker_list.item(0).text()
        self.assertIn("worker-1", first)
        self.assertIn("●", first)
        self.assertIn("2 running", first)
        self.assertIn("last beat", first)
        second = page.worker_list.item(1).text()
        self.assertIn("○", second)
        self.assertIn("0 running", second)
        self.assertIn("1 of 2 workers online", page.worker_note.text())

    def test_no_worker_hides_the_card(self):
        page = self.page([])
        page._fill_workers()
        self.assertTrue(page.worker_card.isHidden())


if __name__ == "__main__":
    unittest.main()
