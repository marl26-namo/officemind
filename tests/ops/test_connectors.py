import unittest

from app.ops import ConnectorError, ConnectorRegistry, Limits, OpsStore, kind_for_type
from app.ops.base import SecretInPayload
from app.ops.connectors import CapabilityDenied, LimitExceeded
from tests.ops.support import Response, Transport, build


class ConnectorFrameworkTests(unittest.TestCase):
    def test_existing_integration_types_map_to_operations_kinds(self):
        self.assertEqual(kind_for_type("REST API"), "HTTP API")
        self.assertEqual(kind_for_type("MCP server"), "MCP server")
        self.assertEqual(kind_for_type("Mobile money"), "Payments")
        self.assertEqual(kind_for_type("Database"), "Database")
        with self.assertRaises(ConnectorError):
            kind_for_type("Not a connector")

    def test_capabilities_show_declared_permissions_and_limits(self):
        support = build()
        capabilities = support["registry"].capabilities(support["connector"]["id"])
        by_operation = {c["operation"]: c for c in capabilities}
        self.assertTrue(by_operation["api.read"]["granted"])
        self.assertTrue(by_operation["api.write"]["granted"])
        self.assertTrue(by_operation["api.write"]["approval"])
        record = support["connector"]
        self.assertEqual(record["limits"]["max_writes_per_hour"], 30)

    def test_missing_permission_blocks_the_call(self):
        support = build()
        reader = support["registry"].add("Reports", "Files and workbooks",
                                         {"root": "//server/reports"}, granted=["files:read"])
        with self.assertRaises(CapabilityDenied):
            support["registry"].check(reader["id"], "files.write", {"path": "a.xlsx"})

    def test_payload_limit_is_enforced(self):
        store = OpsStore(None)
        registry = ConnectorRegistry(store)
        connector = registry.add("Tiny", "HTTP API", {"url": "https://example.com"},
                                 granted=["api:read"], limits=Limits(max_payload_bytes=10))
        with self.assertRaises(LimitExceeded):
            registry.check(connector["id"], "api.read", {"query": "x" * 50})

    def test_write_limit_for_the_hour_is_enforced(self):
        support = build()
        connector = support["registry"].add(
            "One write", "HTTP API", {"url": "https://example.com"},
            granted=["api:read", "api:write"], limits=Limits(max_writes_per_hour=1))
        registry = support["registry"]
        registry.invoke(connector["id"], "api.write", {"value": 1}, transport=Transport())
        with self.assertRaises(LimitExceeded):
            registry.invoke(connector["id"], "api.write", {"value": 2}, transport=Transport())

    def test_update_accepts_limits_value_or_mapping(self):
        support = build()
        connector_id = support["connector"]["id"]
        updated = support["registry"].update(
            connector_id, limits=Limits(max_writes_per_hour=5, max_writes_per_day=9,
                                        max_payload_bytes=1000))
        self.assertEqual(updated["limits"], {"max_writes_per_hour": 5,
                                              "max_writes_per_day": 9,
                                              "max_payload_bytes": 1000})
        mapped = support["registry"].update(
            connector_id, limits={"max_writes_per_hour": 6, "max_writes_per_day": 11,
                                  "max_payload_bytes": 2000})
        self.assertEqual(mapped["limits"]["max_writes_per_hour"], 6)
        again = support["registry"].update(connector_id, name="Renamed")
        self.assertEqual(again["limits"]["max_writes_per_hour"], 6)
        self.assertEqual(again["name"], "Renamed")

    def test_partial_limits_update_keeps_the_other_limits(self):
        support = build()
        connector_id = support["connector"]["id"]
        support["registry"].update(connector_id, limits=Limits(max_writes_per_hour=5,
                                                               max_writes_per_day=9,
                                                               max_payload_bytes=1000))
        partial = support["registry"].update(connector_id,
                                            limits={"max_payload_bytes": 2500})
        self.assertEqual(partial["limits"], {"max_writes_per_hour": 5,
                                              "max_writes_per_day": 9,
                                              "max_payload_bytes": 2500})

    def test_create_accepts_a_mapping_and_saves_a_plain_mapping(self):
        store = OpsStore(None)
        registry = ConnectorRegistry(store)
        connector = registry.add("Mapped", "HTTP API", {"url": "https://example.com"},
                                 granted=["api:read"],
                                 limits={"max_writes_per_hour": 4})
        self.assertEqual(connector["limits"], {"max_writes_per_hour": 4,
                                               "max_writes_per_day": 200,
                                               "max_payload_bytes": 64_000})
        self.assertIsInstance(connector["limits"], dict)

    def test_malformed_limits_are_rejected_with_a_clear_error(self):
        store = OpsStore(None)
        registry = ConnectorRegistry(store)
        bad_values = (
            "thirty", 30, {"max_writes_per_hour": "30"},
            {"max_writes_per_hour": True}, {"max_writes_per_hour": 1.5},
            {"max_writes_per_hour": -1}, {"max_payload_bytes": 0},
            {"max_payload_bytes": 50_000_001}, {"not_a_limit": 3},
        )
        for value in bad_values:
            with self.subTest(value=value):
                with self.assertRaises(ConnectorError) as caught:
                    registry.add("Bad", "HTTP API", {"url": "https://example.com"},
                                 granted=["api:read"], limits=value)
                self.assertIn("limit", str(caught.exception).lower())
        good = registry.add("Good", "HTTP API", {"url": "https://example.com"},
                            granted=["api:read"])
        with self.assertRaises(ConnectorError):
            registry.update(good["id"], limits={"max_writes_per_hour": -3})
        with self.assertRaises(ConnectorError):
            registry.update(good["id"], unknown_field=1)
        self.assertEqual(registry.get(good["id"])["limits"]["max_writes_per_hour"], 30)

    def test_limits_survive_a_json_round_trip(self):
        import json
        support = build()
        connector_id = support["connector"]["id"]
        support["registry"].update(connector_id, limits=Limits(max_writes_per_hour=8))
        stored = support["registry"].get(connector_id)
        reloaded = json.loads(json.dumps(stored))
        support["store"].connectors.put(reloaded)
        again = support["registry"].get(connector_id)
        self.assertEqual(again["limits"]["max_writes_per_hour"], 8)
        self.assertEqual(support["registry"].update(connector_id, name="After load")["limits"],
                         {"max_writes_per_hour": 8, "max_writes_per_day": 200,
                          "max_payload_bytes": 64_000})

    def test_connection_test_needs_a_real_probe(self):
        support = build()
        result = support["registry"].test(support["connector"]["id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("No live connection test", result["detail"])
        self.assertEqual(support["registry"].get(support["connector"]["id"])["status"], "failed")

        good = support["registry"].test(support["connector"]["id"],
                                        probe=lambda record: {"ok": True, "detail": "HTTP 204"})
        self.assertTrue(good["ok"])
        self.assertEqual(good["status"], "connected")

    def test_secrets_never_reach_a_connector_call(self):
        support = build()
        result = Response(200, {"ok": True})
        transport = support["transport"]
        with self.assertRaises(SecretInPayload):
            support["registry"].invoke(support["connector"]["id"], "api.write",
                                       {"password": "hunter2"}, transport=transport)
        self.assertEqual(transport.calls, [])

    def test_existing_integration_imports_without_its_secret(self):
        support = build()
        record = {"id": "custom_1", "name": "Pastel", "type": "REST API",
                  "description": "Pastel API",
                  "config": {"url": "https://pastel.example/api", "token": "live-secret"}}
        connector = support["registry"].add_from_integration(record)
        self.assertEqual(connector["kind"], "HTTP API")
        self.assertEqual(connector["config"], {"url": "https://pastel.example/api"})
        self.assertNotIn("live-secret", str(connector))
        self.assertEqual(connector["granted"], ["api:read"])
        with self.assertRaises(CapabilityDenied):
            support["registry"].check(connector["id"], "api.write", {"a": 1})

    def test_result_verification_reports_a_mismatch(self):
        from app.ops.connectors import VerificationFailed
        with self.assertRaises(VerificationFailed):
            ConnectorRegistry.verify_result("api.write", {"status": 500},
                                            {"status": 200})
        evidence = ConnectorRegistry.verify_result("api.write", {"status": 200, "body": {"id": 7}},
                                                   {"status": 200, "fields": ["id"]})
        self.assertTrue(evidence["verified"])


if __name__ == "__main__":
    unittest.main()
