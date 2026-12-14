"""Tests for Phase 8: listening triggers and the event dispatcher.

These tests do not open a window. They build small workflows and check that an
event starts exactly one run, that a paused workflow starts none, and that a second
identical event starts nothing.
"""
import json
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.automation.listeners import (AutomationService, DatabaseWatcher, EventDispatcher,
                                      FolderWatcher, MailWatcher, TriggerRegistry,
                                      WebhookListener)
from app.automation.runtime import ExecutionManager, ExecutionStore


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


def flow(trigger="webhook", status="active", flow_id="wf_hook", config=None,
         trigger_id="t1", extra_nodes=(), edges=None):
    nodes = [{"id": trigger_id, "type": trigger, "name": "Trigger", "trigger": True,
              "config": dict(config or {})},
             {"id": "work", "type": "code", "name": "Work",
              "config": {"language": "Python", "source": "return {'done': True}"}}]
    nodes.extend(extra_nodes)
    return {"id": flow_id, "name": "Watched", "status": status, "nodes": nodes,
            "edges": edges or [edge(trigger_id, "work")], "links": {"agent_id": ""}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.manager = ExecutionManager(
            db_path=Path(self.tmp.name) / "executions.db", workers=1, poll=0.02).start()
        self.store = self.manager.store

    def tearDown(self):
        self.manager.close()
        self.tmp.cleanup()

    def setup_flows(self, flows):
        registry = TriggerRegistry(None, store=self.store)
        registry.refresh(flows)
        dispatcher = EventDispatcher(self.store, registry, enqueue=self._enqueue)
        return registry, dispatcher

    def _enqueue(self, flow_record, sub, initial, event_id):
        return self.manager.enqueue(flow_record, mode=sub["kind"], initial=initial,
                                    event_id=event_id)

    def wait(self, run_id):
        return self.manager.wait(run_id, timeout=10)


class RegistryTests(Base):
    def test_an_active_webhook_trigger_listens_on_its_path(self):
        registry, _ = self.setup_flows([flow("webhook", config={"path": "/hooks/orders",
                                                                "methods": ["POST"]})])
        subs = registry.subscriptions(active_only=True)
        self.assertEqual([s["kind"] for s in subs], ["webhook"])
        self.assertEqual([s["node_id"] for s in registry.webhook_for("/hooks/orders", "POST")],
                         ["t1"])
        self.assertEqual(registry.webhook_for("/hooks/orders", "GET"), [])
        self.assertEqual(registry.webhook_for("/hooks/other", "POST"), [])

    def test_a_paused_or_draft_workflow_listens_to_nothing(self):
        registry, _ = self.setup_flows([
            flow("webhook", status="paused", config={"path": "/hooks/a"}),
            flow("email_trigger", status="draft", flow_id="wf_mail",
                 config={"folder": "INBOX"})])
        self.assertEqual(registry.subscriptions(active_only=True), [])
        self.assertEqual(len(registry.subscriptions()), 2)
        self.assertEqual([s["status"] for s in registry.subscriptions()], ["paused", "paused"])

    def test_the_saved_trigger_list_is_kept_for_monitoring(self):
        self.setup_flows([flow("schedule", config={"mode": "Daily", "times": ["08:00"]})])
        rows = self.store.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "schedule")
        self.assertEqual(rows[0]["status"], "active")

    def test_a_file_trigger_is_a_trigger_node(self):
        registry, _ = self.setup_flows([flow("file_event", config={"folder": "docs"})])
        self.assertEqual([s["kind"] for s in registry.files()], ["file"])


class DispatcherTests(Base):
    def test_one_event_starts_one_run_and_its_payload_is_the_input(self):
        registry, dispatcher = self.setup_flows([flow("webhook", config={"path": "/hooks/x"})])
        first = dispatcher.dispatch({"source": "webhook", "path": "/hooks/x",
                                     "method": "POST", "payload": {"order_id": 7}})
        self.assertEqual(len(first["runs"]), 1)
        record = self.wait(first["runs"][0]["run_id"])
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["initial"]["order_id"], 7)
        self.assertEqual(record["initial"]["trigger"]["source"], "webhook")
        self.assertEqual(record["mode"], "webhook")

    def test_the_same_event_twice_starts_one_run(self):
        _registry, dispatcher = self.setup_flows([flow("webhook", config={"path": "/hooks/x"})])
        event = {"source": "webhook", "path": "/hooks/x", "method": "POST",
                 "payload": {"n": 1}, "key": "same-event"}
        self.assertEqual(len(dispatcher.dispatch(event)["runs"]), 1)
        again = dispatcher.dispatch(event)
        self.assertFalse(again["accepted"])
        self.assertEqual(again["reason"], "duplicate")
        self.assertEqual(len(self.store.list()), 1)

    def test_an_event_no_workflow_wants_is_saved_as_unmatched(self):
        _registry, dispatcher = self.setup_flows([flow("webhook", config={"path": "/hooks/x"})])
        result = dispatcher.dispatch({"source": "webhook", "path": "/hooks/other",
                                      "method": "POST", "payload": {}})
        self.assertEqual(result["reason"], "unmatched")
        self.assertEqual(self.store.events()[0]["status"], "unmatched")

    def test_a_paused_workflow_does_not_run(self):
        _registry, dispatcher = self.setup_flows([
            flow("webhook", status="paused", config={"path": "/hooks/x"})])
        result = dispatcher.dispatch({"source": "webhook", "path": "/hooks/x",
                                      "method": "POST", "payload": {}})
        self.assertEqual(result["runs"], [])
        self.assertEqual(self.store.list(), [])

    def test_two_workflows_on_one_path_each_get_a_run(self):
        _registry, dispatcher = self.setup_flows([
            flow("webhook", flow_id="wf_a", config={"path": "/hooks/shared"}),
            flow("webhook", flow_id="wf_b", config={"path": "/hooks/shared"})])
        result = dispatcher.dispatch({"source": "webhook", "path": "/hooks/shared",
                                      "method": "POST", "payload": {"v": 2}})
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual({r["flow_id"] for r in result["runs"]}, {"wf_a", "wf_b"})


class WebhookTests(Base):
    def setUp(self):
        super().setUp()
        self.registry, self.dispatcher = self.setup_flows([
            flow("webhook", config={"path": "/hooks/orders", "methods": ["POST"],
                                    "secret": "s3cret"}),
            flow("webhook", flow_id="wf_open", trigger_id="t2",
                 config={"path": "/hooks/open", "methods": ["POST", "GET"]})])
        self.listener = WebhookListener(self.registry, self.dispatcher)

    def post(self, path, payload, headers=None, method="POST"):
        body = json.dumps(payload).encode() if payload is not None else b""
        return self.listener.handle(method, path, headers or {}, body)

    def test_a_request_starts_the_workflow_and_answers_at_once(self):
        code, body = self.post("/hooks/open", {"order_id": 5})
        self.assertEqual(code, 202)
        self.assertTrue(body["run_id"].startswith("run_"))
        self.assertEqual(body["workflow"], "Watched")
        record = self.wait(body["run_id"])
        self.assertEqual(record["initial"]["order_id"], 5)

    def test_a_missing_or_wrong_token_is_refused(self):
        self.assertEqual(self.post("/hooks/orders", {"a": 1})[0], 401)
        self.assertEqual(self.post("/hooks/orders", {"a": 1},
                                   {"X-Webhook-Token": "nope"})[0], 401)
        self.assertEqual(self.post("/hooks/orders", {"a": 1},
                                   {"X-Webhook-Token": "s3cret"})[0], 202)

    def test_the_path_may_be_the_node_address(self):
        code, body = self.post("/hooks/t2", {"x": 1})
        self.assertEqual(code, 202)
        self.assertEqual(body["workflow"], "Watched")

    def test_a_method_the_trigger_does_not_allow_is_refused(self):
        code, body = self.post("/hooks/orders", {}, {"X-Webhook-Token": "s3cret"},
                               method="DELETE")
        self.assertEqual(code, 405)

    def test_an_unknown_path_is_not_found(self):
        self.assertEqual(self.post("/hooks/unknown", {})[0], 404)

    def test_a_retried_request_is_not_a_second_run(self):
        first = self.post("/hooks/open", {"n": 1}, {"X-Event-Id": "abc"})
        second = self.post("/hooks/open", {"n": 1}, {"X-Event-Id": "abc"})
        self.assertEqual(first[0], 202)
        self.assertEqual(second[0], 200)
        self.assertTrue(second[1]["duplicate"])
        self.assertEqual(len(self.store.list()), 1)

    def test_a_body_that_is_not_json_is_refused(self):
        code, body = self.listener.handle(
            "POST", "/hooks/open", {"Content-Type": "application/json"}, b"{nope")
        self.assertEqual(code, 400)
        self.assertIn("JSON", body["error"])

    def test_the_server_answers_over_http(self):
        listener = WebhookListener(self.registry, self.dispatcher, port=0)
        self.assertTrue(listener.start(), listener.error)
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{listener.port}/hooks/open",
                data=json.dumps({"order_id": 9}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=5) as answer:
                body = json.loads(answer.read())
                self.assertEqual(answer.status, 202)
            self.assertIn("run_id", body)
        finally:
            listener.stop()
        self.assertFalse(listener.running)

    def test_a_missing_token_cannot_be_bypassed_over_http(self):
        listener = WebhookListener(self.registry, self.dispatcher, port=0)
        listener.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{listener.port}/hooks/orders",
                data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 401)
        finally:
            listener.stop()


class DatabaseTests(Base):
    def setUp(self):
        super().setUp()
        self.db = Path(self.tmp.name) / "shop.db"
        connection = sqlite3.connect(self.db)
        connection.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY, customer TEXT, "
                           "status TEXT)")
        connection.execute("INSERT INTO orders(id, customer, status) VALUES(1,'A','paid')")
        connection.commit()
        connection.close()

    def watcher(self, event="New row", watch=""):
        self.registry, self.dispatcher = self.setup_flows([flow(
            "db_event", config={"database": str(self.db), "table": "orders",
                                "event": event, "key_column": "id",
                                "watch_column": watch, "limit": 50})])
        return DatabaseWatcher(self.registry, self.dispatcher, store=self.store)

    def add(self, row_id, customer="B", status="pending"):
        connection = sqlite3.connect(self.db)
        connection.execute("INSERT INTO orders(id, customer, status) VALUES(?,?,?)",
                           (row_id, customer, status))
        connection.commit()
        connection.close()

    def test_an_old_row_does_not_start_a_run(self):
        watcher = self.watcher()
        self.assertEqual(watcher.poll(), [])
        self.assertEqual(self.store.list(), [])

    def test_a_new_row_starts_one_run_and_only_once(self):
        watcher = self.watcher()
        watcher.poll()                       # remember row 1
        self.add(2, "John")
        first = watcher.poll()
        self.assertEqual(len(first), 1)
        self.assertEqual(len(first[0]["runs"]), 1)
        record = self.wait(first[0]["runs"][0]["run_id"])
        self.assertEqual(record["initial"]["row"]["customer"], "John")
        self.assertEqual(watcher.poll(), [])
        self.assertEqual(len(self.store.list()), 1)

    def test_a_changed_row_is_seen_with_the_time_column(self):
        connection = sqlite3.connect(self.db)
        connection.execute("ALTER TABLE orders ADD COLUMN updated_at TEXT")
        connection.execute("UPDATE orders SET updated_at='2026-01-01' WHERE id=1")
        connection.commit()
        connection.close()
        watcher = self.watcher("Updated row", watch="updated_at")
        watcher.poll()                       # remember 2026-01-01
        connection = sqlite3.connect(self.db)
        connection.execute("UPDATE orders SET status='shipped', updated_at='2026-02-01' "
                           "WHERE id=1")
        connection.commit()
        connection.close()
        events = watcher.poll()
        self.assertEqual(len(events), 1)
        self.assertEqual(self.store.list()[0]["initial"]["row"]["status"], "shipped")
        self.assertEqual(watcher.poll(), [])

    def test_a_condition_limits_the_rows(self):
        self.registry, self.dispatcher = self.setup_flows([flow(
            "db_event", config={"database": str(self.db), "table": "orders",
                                "event": "New row", "key_column": "id",
                                "where": "status = 'pending'"})])
        watcher = DatabaseWatcher(self.registry, self.dispatcher, store=self.store)
        watcher.poll()
        self.add(2, "B", "paid")
        self.assertEqual(watcher.poll(), [])
        self.add(3, "C", "pending")
        self.assertEqual(len(watcher.poll()), 1)

    def test_a_deleted_row_is_seen(self):
        watcher = self.watcher("Deleted row")
        watcher.poll()
        connection = sqlite3.connect(self.db)
        connection.execute("DELETE FROM orders WHERE id=1")
        connection.commit()
        connection.close()
        events = watcher.poll()
        self.assertEqual(len(events), 1)
        self.assertEqual(self.store.list()[0]["initial"]["key"], "1")

    def test_a_missing_database_is_reported_not_raised(self):
        self.registry, self.dispatcher = self.setup_flows([flow(
            "db_event", config={"database": str(Path(self.tmp.name) / "none.db"),
                                "table": "orders"})])
        watcher = DatabaseWatcher(self.registry, self.dispatcher, store=self.store)
        self.assertEqual(watcher.poll(), [])
        self.assertIn("does not exist", watcher.last_error)


class FolderTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = Path(self.tmp.name) / "inbox"
        self.folder.mkdir()
        (self.folder / "old.txt").write_text("old")

    def watcher(self, events="New file"):
        self.registry, self.dispatcher = self.setup_flows([flow(
            "file_event", config={"folder": str(self.folder), "events": events})])
        return FolderWatcher(self.registry, self.dispatcher, store=self.store)

    def test_new_files_start_runs_but_the_old_one_does_not(self):
        watcher = self.watcher()
        self.assertEqual(watcher.poll(), [])          # remembers old.txt
        (self.folder / "new.txt").write_text("new")
        first = watcher.poll()
        self.assertEqual(len(first), 1)
        self.assertEqual(self.store.list()[0]["initial"]["name"], "new.txt")
        self.assertEqual(watcher.poll(), [])

    def test_a_changed_file_starts_a_run(self):
        watcher = self.watcher("Changed file")
        watcher.poll()
        (self.folder / "old.txt").write_text("changed content")
        events = watcher.poll()
        self.assertEqual(len(events), 1)
        self.assertEqual(self.store.list()[0]["initial"]["event"], "changed")

    def test_a_deleted_file_starts_a_run(self):
        watcher = self.watcher("Deleted file")
        watcher.poll()
        (self.folder / "old.txt").unlink()
        events = watcher.poll()
        self.assertEqual(len(events), 1)
        self.assertEqual(self.store.list()[0]["initial"]["event"], "deleted")


class MailTests(Base):
    def watcher(self, config):
        self.registry, self.dispatcher = self.setup_flows(
            [flow("email_trigger", flow_id="wf_mail", config=config)])
        self.messages = [
            {"from": "boss@acme.test", "subject": "Invoice 42", "text": "Please pay",
             "external_id": "<msg-1@acme>", "attachments": ["invoice.pdf"], "folder": "INBOX"},
            {"from": "spam@other.test", "subject": "Hello", "text": "Hi",
             "external_id": "<msg-2@other>", "attachments": [], "folder": "INBOX"},
        ]
        self.fetched = 0

        def fetch(cfg, limit=10, unread_only=True, mark_read=False):
            self.fetched += 1
            return list(self.messages)

        class Mail:
            can_receive_email = True

        return MailWatcher(self.registry, self.dispatcher, mail=Mail(), fetch=fetch)

    def test_only_mail_from_the_chosen_sender_starts_the_workflow(self):
        watcher = self.watcher({"folder": "INBOX", "from_contains": "boss@"})
        results = watcher.poll()
        self.assertEqual(len(results), 1)
        self.assertEqual(self.store.list()[0]["initial"]["message"]["subject"], "Invoice 42")

    def test_a_subject_filter_and_an_attachment_filter_work(self):
        watcher = self.watcher({"subject_contains": "invoice", "has_attachment": True})
        self.assertEqual(len(watcher.poll()), 1)
        watcher = self.watcher({"subject_contains": "no such words"})
        self.assertEqual(watcher.poll(), [])

    def test_a_message_read_twice_starts_one_run(self):
        watcher = self.watcher({"from_contains": "boss@"})
        watcher.poll()
        self.assertEqual(watcher.poll(), [])
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(self.fetched, 2)

    def test_no_mail_setup_is_reported_not_raised(self):
        self.registry, self.dispatcher = self.setup_flows(
            [flow("email_trigger", flow_id="wf_mail", config={})])
        watcher = MailWatcher(self.registry, self.dispatcher)
        self.assertEqual(watcher.poll(), [])
        self.assertIn("mailbox is not set up", watcher.last_error)


class ServiceTests(Base):
    def service(self, flows, port=0):
        service = AutomationService(None, self.manager, port=port)
        service.registry.refresh(flows)
        return service

    def test_status_reports_the_listeners_and_the_queue(self):
        service = self.service([flow("webhook", config={"path": "/hooks/x"})])
        status = service.status()
        self.assertEqual(status["counts"]["triggers"], 1)
        self.assertEqual(status["counts"]["active"], 1)
        self.assertEqual(status["listeners"][0]["key"], "/hooks/x")
        self.assertIn("queue", status)

    def test_an_event_starts_the_workflow_through_the_service(self):
        service = self.service([flow("webhook", config={"path": "/hooks/x"})])
        service.start()
        try:
            code, body = service.webhooks.handle(
                "POST", "/hooks/x", {"Content-Type": "application/json"},
                b'{"order": 3}')
            self.assertEqual(code, 202)
            record = service.manager.wait(body["run_id"], timeout=10)
            self.assertEqual(record["initial"]["order"], 3)
        finally:
            service.stop()

    def test_the_clock_starts_only_live_workflows(self):
        clock = {"mode": "Daily", "times": ["08:00"]}
        active = flow("schedule", flow_id="wf_clock", config=clock)
        paused = flow("schedule", status="paused", flow_id="wf_sleep", config=clock)
        service = self.service([active, paused])
        from datetime import datetime
        result = service.tick(datetime(2026, 12, 14, 8, 0))
        self.assertEqual(len(result["started"]), 1)
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(self.store.list()[0]["flow_id"], "wf_clock")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ExecutionStore(Path(self.tmp.name) / "s.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_an_event_key_can_be_saved_only_once(self):
        first = self.store.record_event("webhook:1", source="webhook", payload={"a": 1})
        second = self.store.record_event("webhook:1", source="webhook", payload={"a": 1})
        self.assertTrue(first)
        self.assertIsNone(second)
        self.assertEqual(self.store.event_counts()["total"], 1)

    def test_a_cursor_survives_a_new_store(self):
        self.store.set_cursor("dbwatch:x", '{"key": "9"}')
        path = self.store.path
        self.store.close()
        self.store = ExecutionStore(path)
        self.assertEqual(self.store.cursor("dbwatch:x"), '{"key": "9"}')
        self.assertEqual(self.store.cursor("missing"), "")


if __name__ == "__main__":
    unittest.main()
