import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from app.data import sample
from app.services import node_config as nc
from app.services.integrations import sync_catalog
from app.services.approvals import ApprovalStore
from app.services.connections import ConnectionStore
from app.services.datastore import RecordStore
from app.services.executor import Executor, Response, build_request, evaluate
from app.services.runs import RunStore, mask
from app.services.vault import CredentialVault, hydrate, strip
from app.services.workspace import Workspace


def make_ws():
    root = tempfile.mkdtemp()
    return Workspace.create(root, "Acme", "correct horse battery 9!")


class StoreTests(unittest.TestCase):
    def test_record_store_roundtrip_on_disk_and_memory(self):
        for ws in (make_ws(), None):
            s = RecordStore(ws, "runs")
            r = s.put({"id": "a1", "x": 1})
            self.assertEqual(s.get("a1")["x"], 1)
            self.assertEqual([i["id"] for i in s.list()], ["a1"])
            s.delete("a1")
            self.assertIsNone(s.get("a1"))
            self.assertEqual(r["id"], "a1")

    def test_bad_ids_rejected(self):
        with self.assertRaises(ValueError):
            RecordStore(None, "runs").put({"id": "../evil"})

    def test_files_are_encrypted(self):
        ws = make_ws()
        RecordStore(ws, "credentials").put({"id": "c", "secret": "TOPSECRET"})
        raw = (ws.path / "credentials" / "c.json").read_text()
        self.assertNotIn("TOPSECRET", raw)


PAY_RECORD = {"id": "custom_pay", "name": "Pay provider", "type": "Mobile money",
              "description": "", "config": {"url": "https://api.pay.example/v1"}}


class VaultTests(unittest.TestCase):
    def setUp(self):
        sync_catalog([PAY_RECORD], set())
        self.addCleanup(sync_catalog, [], set())

    def cfg(self):
        c = nc.default_config("custom_pay", "Collect payment")
        c["connection"] = {"url": "https://x.io", "api_key": "K1", "merchant_id": "M"}
        c["endpoints"][0]["auth"].update(mode="Bearer token", token="T1")
        return c

    def test_strip_and_hydrate(self):
        self.original = self.cfg()
        clean, secrets = strip(self.original)
        self.assertEqual(clean["connection"]["api_key"], "")
        self.assertEqual(clean["endpoints"][0]["auth"]["token"], "")
        self.assertEqual(clean["connection"]["merchant_id"], "M")
        self.assertEqual(clean["endpoints"][0]["body"][0]["key"], "amount")     # field names are not secrets
        ep = nc.new_endpoint("x", "POST", "/", [("a", "text", "1")])
        ep["auth"].update(mode="API key", key="K9")
        self.assertEqual(strip({"auth": ep["auth"]})[1], {"auth/key": "K9"})
        self.assertEqual(hydrate(clean, secrets), self.original)
        self.assertEqual(hydrate(clean, secrets)["connection"]["api_key"], "K1")

    def test_vault_keeps_secrets_out_of_flow_and_cleans_up(self):
        vault = CredentialVault(make_ws())
        nodes = [{"id": "n1", "type": "custom_pay", "config": self.cfg()}]
        clean = vault.strip_nodes("wf1", nodes)
        self.assertNotIn("K1", str(clean))
        back = vault.hydrate_nodes("wf1", clean)
        self.assertEqual(back[0]["config"]["connection"]["api_key"], "K1")
        vault.strip_nodes("wf1", [])                     # node deleted -> secrets deleted
        self.assertEqual(vault.store.list(), [])


class ExecutorTests(unittest.TestCase):
    def flow(self, cfg_http, extra_nodes=(), extra_edges=()):
        nodes = [{"id": "t", "type": "manual", "name": "Start", "trigger": True,
                  "config": {"sample": [{"key": "amount", "value": "7000"}, {"key": "phone", "value": "99"}]}},
                 {"id": "h", "type": "http", "name": "Call", "config": cfg_http}, *extra_nodes]
        edges = [{"from": "t", "port": 0, "to": "h"}, *extra_edges]
        return {"id": "wf", "name": "T", "nodes": nodes, "edges": edges}

    def test_request_building(self):
        ep = nc.new_endpoint("c", "POST", "/pay", [("amount", "number", "{{amount}}"), ("to", "text", "{{phone}}")],
                             [("q", "{{phone}}")])
        req = build_request(ep, {"url": "https://api.x/v1/", "api_key": "K"}, {"amount": "70", "phone": "9"})
        self.assertEqual(req["url"], "https://api.x/v1/pay?q=9")
        self.assertEqual(req["body"], '{"amount": 70, "to": "9"}')
        self.assertEqual(req["headers"]["Authorization"], "Bearer K")

    def test_live_run_uses_transport_and_saves_response(self):
        sent = []
        ep = nc.new_endpoint("h", "POST", "https://api.x/pay", [("amount", "number", "{{amount}}")])
        ep["auth"]["mode"] = "None"
        ep["save_as"] = "pay"
        ep["id"] = "e"

        def transport(req):
            sent.append(req)
            return Response(201, {"id": "P9"})
        res = Executor(self.flow(ep), transport=transport, dry_run=False).run()
        self.assertEqual(res["status"], "success")
        self.assertEqual(sent[0]["body"], '{"amount": 7000}')

    def test_dry_run_sends_nothing_and_masks_secrets(self):
        ep = nc.new_endpoint("h", "GET", "https://api.x/a")
        ep["auth"].update(mode="Bearer token", token="SECRET")
        res = Executor(self.flow(ep), transport=lambda r: 1 / 0).run()
        self.assertEqual(res["status"], "success")
        self.assertNotIn("SECRET", str(res))

    def test_http_error_fails_run(self):
        ep = nc.new_endpoint("h", "GET", "https://api.x/a")
        ep["auth"]["mode"] = "None"
        res = Executor(self.flow(ep), transport=lambda r: Response(500, "x"), dry_run=False).run()
        self.assertEqual(res["status"], "error")

    def test_a_plain_step_is_recorded_for_the_agent(self):
        self.assertEqual(nc.profile_for("task"), "task")
        self.assertIn("what to do", " ".join(nc.problems("task", nc.default_config("task"))))
        ready = {**nc.default_config("task"), "instruction": "Back up the files"}
        self.assertEqual(nc.problems("task", ready), [])
        flow = {"id": "wf", "name": "T", "links": {"agent_id": ""},
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {"sample": []}},
                          {"id": "k", "type": "task", "name": "Wrap up", "config": ready}],
                "edges": [{"from": "t", "port": 0, "to": "k"}]}
        res = Executor(flow).run()
        self.assertEqual(res["status"], "success")
        self.assertIn("Back up the files", res["steps"][1]["note"])

    def test_if_branches(self):
        cond = {"combine": "AND", "rules": [{"left": "{{amount}}", "op": "greater than", "right": "5000"}]}
        self.assertTrue(evaluate(cond, {"amount": "7000"}))
        self.assertFalse(evaluate(cond, {"amount": "10"}))
        ep = nc.new_endpoint("h", "GET", "https://api.x/a")
        ep["auth"]["mode"] = "None"
        flow = {"id": "wf", "name": "T", "edges": [{"from": "t", "port": 0, "to": "i"},
                                                    {"from": "i", "port": 0, "to": "h"}],
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {"sample": [
                    {"key": "amount", "value": "10"}]}},
                          {"id": "i", "type": "if", "config": cond}, {"id": "h", "type": "http", "config": ep}]}
        res = Executor(flow).run()
        self.assertEqual([s["name"] if "name" in s else s["type"] for s in res["steps"]], ["manual", "if"])


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        sync_catalog([PAY_RECORD], set())
        self.addCleanup(sync_catalog, [], set())

    VALUES = {"environment": "Live", "url": "https://api.pay.example/v1", "merchant_id": "M1", "api_key": "KEY1"}

    def test_crud_validation_and_usage(self):
        ws = make_ws()
        store = ConnectionStore(ws)
        with self.assertRaises(ValueError):
            store.save("Bad", "Mobile money", {"url": "nope"})
        rec = store.save("Airtel (Live)", "Mobile money", self.VALUES)
        with self.assertRaises(ValueError):                         # duplicate name
            store.save("airtel (live)", "Mobile money", self.VALUES)
        store.save("Airtel (Live)", "Mobile money", self.VALUES | {"api_key": "KEY2"}, rec["id"])
        self.assertEqual(store.values(rec["id"])["api_key"], "KEY2")
        self.assertEqual([c["name"] for c in store.list("Mobile money")], ["Airtel (Live)"])
        self.assertEqual(store.list("Database"), [])
        flow = {"id": "wf", "name": "Pay", "nodes": [{"id": "n", "type": "custom_pay",
                "config": {"connection_id": rec["id"]}}], "edges": []}
        ws.save_flow("pay", __import__("app.services.flows", fromlist=["x"]).new_flow("Pay") | {"nodes": flow["nodes"]})
        self.assertEqual(store.usage(rec["id"]), ["Pay"])
        store.remove(rec["id"])
        self.assertIsNone(store.get(rec["id"]))

    def test_executor_uses_central_connection_and_reports_removed(self):
        store = ConnectionStore(None)
        rec = store.save("Airtel", "Mobile money", self.VALUES)
        cfg = nc.default_config("custom_pay", "Collect payment")
        cfg["connection_id"] = rec["id"]
        flow = {"id": "wf", "name": "T", "edges": [{"from": "t", "port": 0, "to": "a"}],
                "nodes": [{"id": "t", "type": "manual", "trigger": True, "config": {"sample": []}},
                          {"id": "a", "type": "custom_pay", "config": cfg}]}
        sent = []
        res = Executor(flow, transport=lambda r: sent.append(r) or Response(200, {}), dry_run=False,
                       connections=store).run()
        self.assertEqual(res["status"], "success")
        self.assertTrue(sent[0]["url"].startswith("https://api.pay.example/v1/collections"))
        self.assertEqual(sent[0]["headers"]["Authorization"], "Bearer KEY1")
        store.remove(rec["id"])
        res = Executor(flow, dry_run=False, connections=store, transport=lambda r: 1 / 0).run()
        self.assertEqual(res["status"], "error")


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        # The app ships with no agents; this test brings its own.
        old = (list(sample.EMPLOYEES), list(sample.AGENTS))
        self.addCleanup(lambda: (sample.EMPLOYEES.__setitem__(slice(None), old[0]),
                                 sample.AGENTS.__setitem__(slice(None), old[1])))
        sample.EMPLOYEES[:] = [{"id": "emp-alinafe", "name": "A", "position": "Head", "department": "F", "manager_id": ""},
                               {"id": "emp-chipo", "name": "C", "position": "Officer", "department": "F", "manager_id": "emp-alinafe"}]
        sample.AGENTS[:] = [{"id": "ag-finance", "name": "Finance Agent", "employee_id": "emp-chipo"},
                            {"id": "ag-headfin", "name": "Head Agent", "employee_id": "emp-alinafe"}]

    def make(self, mode):
        store = ApprovalStore(make_ws())
        cfg = {"approvers": ["ag-finance", "ag-headfin"], "mode": mode, "timeout_hours": 1, "on_timeout": "Reject"}
        return store, store.create(flow_id="wf", flow_name="F", run_id="r", node_id="n", config=cfg)

    def test_any_all_and_order(self):
        store, r = self.make(nc.APPROVAL_MODES[0])
        self.assertEqual(store.decide(r["id"], "emp-chipo", True)["status"], "approved")
        store, r = self.make(nc.APPROVAL_MODES[1])
        self.assertEqual(store.decide(r["id"], "emp-chipo", True)["status"], "pending")
        self.assertEqual(store.decide(r["id"], "emp-alinafe", True)["status"], "approved")
        store, r = self.make(nc.APPROVAL_MODES[2])
        self.assertEqual([x["id"] for x in store.for_employee("emp-alinafe")], [])
        store.decide(r["id"], "emp-chipo", True)
        self.assertEqual(len(store.for_employee("emp-alinafe")), 1)

    def test_timeout_and_escalation(self):
        store, r = self.make(nc.APPROVAL_MODES[0])
        later = datetime.now(timezone.utc) + timedelta(hours=2)
        store.expire_due(later)
        self.assertEqual(store.store.get(r["id"])["status"], "rejected")
        with self.assertRaises(ValueError):
            store.decide(r["id"], "emp-chipo", True)

    def test_run_store_masks_and_prunes(self):
        self.assertEqual(mask({"Authorization": "Bearer x", "a": 1})["Authorization"], "••••")
        runs = RunStore(None)
        for _ in range(3):
            runs.save({"flow_id": "wf", "started": datetime.now().isoformat()})
        self.assertEqual(len(runs.for_flow("wf")), 3)


if __name__ == "__main__":
    unittest.main()
