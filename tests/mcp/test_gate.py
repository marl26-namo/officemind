import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from mcp_servers.common.gate import (
    AccessDenied, Guard, app_online, classify, decide, install, list_pending,
    load_policy, request_approval, save_policy, tail_events, touch_heartbeat,
)
from mcp_servers.common.gate.policy import check_paths, server_policy


class FakeMcp:
    """Mimics FastMCP's ``mcp.tool(...)`` decorator factory."""

    def __init__(self):
        self.tools = {}

    def tool(self, *args, **kwargs):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


class Ann:
    def __init__(self, **kw):
        self.readOnlyHint = kw.get("ro", False)
        self.destructiveHint = kw.get("de", False)


class GateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def set_policy(self, **server):
        save_policy({"servers": {"word": server}}, self.home)

    def test_classify(self):
        self.assertEqual(classify(Ann(ro=True)), "read")
        self.assertEqual(classify(Ann(de=True)), "destructive")
        self.assertEqual(classify(Ann()), "write")
        self.assertEqual(classify(None), "write")
        self.assertEqual(classify({"readOnlyHint": True}), "read")

    def test_defaults_allow_read_and_require_approval_for_writes(self):
        sp = server_policy(load_policy(self.home), "word")
        self.assertEqual(sp["default"], {"read": "allow", "write": "ask", "destructive": "ask"})

    def test_corrupt_policy_fails_closed(self):
        (self.home / "policy.json").write_text("{not json")
        sp = server_policy(load_policy(self.home), "word")
        self.assertEqual(set(sp["default"].values()), {"ask"})

    def test_allow_runs_and_is_audited(self):
        self.set_policy(default={"read": "allow"})
        guard = Guard("word", "Microsoft Word", self.home)
        guard.authorize("get_text", "read", {"filename": "a.docx"})
        events = tail_events(home=self.home)
        self.assertEqual(events[0]["outcome"], "allowed")

    def test_deny_override_beats_category(self):
        self.set_policy(default={"write": "allow"}, tools={"add_paragraph": "deny"})
        guard = Guard("word", "Word", self.home)
        guard.authorize("add_heading", "write", {})
        with self.assertRaises(AccessDenied):
            guard.authorize("add_paragraph", "write", {})

    def test_disabled_server_denies_everything(self):
        self.set_policy(enabled=False)
        with self.assertRaises(AccessDenied):
            Guard("word", "Word", self.home).authorize("get_text", "read", {})

    def test_ask_fails_fast_when_app_not_running(self):
        started = time.time()
        with self.assertRaises(AccessDenied) as ctx:
            Guard("word", "Word", self.home).authorize("save", "write", {})
        self.assertLess(time.time() - started, 2)
        self.assertIn("not running", str(ctx.exception))

    def _approve_later(self, decision):
        def run():
            for _ in range(100):
                pending = list_pending(self.home)
                if pending:
                    decide(pending[0]["id"], decision, self.home)
                    return
                time.sleep(0.05)
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)

    def test_approval_roundtrip_and_session_grant(self):
        touch_heartbeat(self.home)
        guard = Guard("word", "Word", self.home)
        self._approve_later("approve_session")
        guard.authorize("add_table", "write", {"filename": "x.docx", "password": "hunter2"})
        # second call needs no new approval
        guard.authorize("add_table", "write", {"filename": "x.docx"})
        self.assertEqual(list_pending(self.home), [])

    def test_rejection_denies(self):
        touch_heartbeat(self.home)
        self._approve_later("deny")
        with self.assertRaises(AccessDenied):
            Guard("word", "Word", self.home).authorize("delete_x", "destructive", {})

    def test_secrets_never_reach_pending_file(self):
        touch_heartbeat(self.home)
        seen = {}

        def peek():
            for _ in range(100):
                pending = list_pending(self.home)
                if pending:
                    seen.update(pending[0])
                    decide(pending[0]["id"], "approve", self.home)
                    return
                time.sleep(0.05)
        thread = threading.Thread(target=peek)
        thread.start()
        outcome = request_approval("word", "Word", "protect", "write",
                                   {"password": "hunter2", "filename": "a.docx"},
                                   home=self.home, timeout=5, poll=0.05)
        thread.join()
        self.assertEqual(outcome, "approve")
        self.assertNotIn("hunter2", json.dumps(seen))

    def test_timeout(self):
        touch_heartbeat(self.home)
        self.assertEqual(request_approval("word", "Word", "t", "write", {},
                                          home=self.home, timeout=0.2, poll=0.05), "timeout")

    def test_heartbeat_staleness(self):
        touch_heartbeat(self.home)
        self.assertTrue(app_online(self.home))
        self.assertFalse(app_online(self.home, now=lambda: time.time() + 60))

    def test_decide_rejects_bad_ids(self):
        with self.assertRaises(ValueError):
            decide("../../evil", "approve", self.home)

    def test_allowed_dirs(self):
        allowed = self.home / "docs"
        allowed.mkdir()
        sp = {"allowed_dirs": [str(allowed)]}
        self.assertIsNone(check_paths(sp, {"filename": str(allowed / "a.docx")}))
        self.assertIsNotNone(check_paths(sp, {"filename": str(self.home / "other.docx")}))
        self.assertIsNotNone(check_paths(sp, {"filename": str(allowed / ".." / "x.docx")}))
        self.assertIsNone(check_paths(sp, {"text": "/anywhere"}))

    def test_install_wraps_sync_and_async_tools(self):
        self.set_policy(default={"read": "allow", "write": "deny", "destructive": "deny"})
        mcp = FakeMcp()
        install(mcp, "word", "Word", self.home)

        @mcp.tool(annotations=Ann(ro=True))
        def read_it(filename: str):
            return "text:" + filename

        @mcp.tool(annotations=Ann(de=True))
        async def wipe(filename: str):
            return "wiped"

        self.assertEqual(mcp.tools["read_it"]("a.docx"), "text:a.docx")
        with self.assertRaises(Exception) as ctx:
            asyncio.run(mcp.tools["wipe"](filename="a.docx"))
        self.assertIn("blocked", str(ctx.exception))
        self.assertTrue(asyncio.iscoroutinefunction(mcp.tools["wipe"]))
        self.assertEqual(mcp.tools["read_it"].__name__, "read_it")


if __name__ == "__main__":
    unittest.main()
