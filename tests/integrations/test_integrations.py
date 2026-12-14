import json
import tempfile
import unittest
from pathlib import Path

from app.data.integrations import CATALOG, ONLINE_PLUGINS
from app.services.integrations import (
    INTEGRATION_TYPES, InstalledPlugins, IntegrationError, IntegrationStore,
    actions_for, clean_config, sync_catalog, validate_integration, visible_fields,
)


class TypeSchemaTests(unittest.TestCase):
    def test_every_type_has_fields_and_actions(self):
        for name, spec in INTEGRATION_TYPES.items():
            self.assertTrue(spec.fields, name)
            self.assertTrue(spec.actions, name)
            keys = [f.key for f in spec.fields]
            self.assertEqual(len(keys), len(set(keys)), name)
            for f in spec.fields:
                if f.when:
                    pairs = (f.when,) if isinstance(f.when[0], str) else tuple(f.when)
                    for key, value in pairs:
                        self.assertIn(key, keys, f"{name}.{f.key}")
                        self.assertIn(value,
                                      {o for other in spec.fields if other.key == key
                                       for o in other.options}, f"{name}.{f.key}")

    def test_fields_change_with_authentication_choice(self):
        keys = lambda v: {f.key for f in visible_fields("REST API", v)}
        self.assertNotIn("token", keys({}))
        self.assertIn("token", keys({"auth": "Bearer token"}))
        self.assertTrue({"username", "password"} <= keys({"auth": "Basic"}))
        self.assertTrue({"header_name", "api_key"} <= keys({"auth": "API key"}))

    def test_mcp_connection_switches_url_for_tunnel(self):
        self.assertIn("url", {f.key for f in visible_fields("MCP server", {})})
        tunnel = {f.key for f in visible_fields("MCP server", {"connection": "Tunnel"})}
        self.assertIn("tunnel", tunnel)
        self.assertNotIn("url", tunnel)


class ValidationTests(unittest.TestCase):
    def test_name_is_required_and_unique(self):
        errors = validate_integration("REST API", " ", {"url": "https://a.example/v1"})
        self.assertIn("name", errors)
        errors = validate_integration("REST API", "crm", {"url": "https://a.example/v1"}, ["CRM"])
        self.assertIn("name", errors)

    def test_required_url_and_json(self):
        errors = validate_integration("REST API", "X", {"url": "ftp://a.example", "headers": "[1]"})
        self.assertIn("url", errors)
        self.assertIn("headers", errors)
        self.assertEqual({}, validate_integration(
            "REST API", "X", {"url": "https://a.example", "headers": '{"A": "b"}'}))

    def test_hidden_fields_are_not_required(self):
        values = {"connection": "Tunnel", "tunnel": "dev", "auth": "None"}
        self.assertEqual({}, validate_integration("MCP server", "Local", values))

    def test_required_secret_when_auth_selected(self):
        errors = validate_integration(
            "REST API", "X", {"url": "https://a.example", "auth": "Bearer token"})
        self.assertIn("token", errors)

    def test_localhost_http_allowed_other_http_not(self):
        ok = validate_integration("REST API", "X", {"url": "http://localhost:8000/api"})
        bad = validate_integration("REST API", "X", {"url": "http://example.com"})
        self.assertEqual({}, ok)
        self.assertIn("url", bad)

    def test_webhook_path_must_start_with_slash(self):
        errors = validate_integration(
            "Webhook", "Orders", {"direction": "Incoming (trigger)", "path": "orders"})
        self.assertIn("path", errors)

    def test_unknown_type(self):
        self.assertIn("type", validate_integration("Nope", "X", {}))

    def test_clean_config_drops_hidden_values(self):
        config = clean_config("REST API", {
            "url": " https://a.example ", "auth": "Basic", "username": "u",
            "password": "p", "token": "stale"})
        self.assertNotIn("token", config)
        self.assertEqual(config["url"], "https://a.example")
        self.assertEqual(config["method"], "GET")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "custom_integrations.json"

    def test_add_update_remove_round_trip(self):
        store = IntegrationStore(self.path)
        rec = store.add("CRM", "REST API", "Our CRM", {"url": "https://crm.example/api"})
        self.assertEqual(IntegrationStore(self.path).get(rec["id"])["name"], "CRM")
        store.update(rec["id"], "CRM v2", "REST API", "", {"url": "https://crm.example/v2"})
        self.assertEqual(IntegrationStore(self.path).items()[0]["config"]["url"],
                         "https://crm.example/v2")
        store.remove(rec["id"])
        self.assertEqual(IntegrationStore(self.path).items(), [])

    def test_duplicate_name_rejected_but_own_name_allowed_on_update(self):
        store = IntegrationStore(self.path)
        a = store.add("A", "REST API", "", {"url": "https://a.example"})
        store.add("B", "REST API", "", {"url": "https://b.example"})
        with self.assertRaises(IntegrationError):
            store.add("a", "REST API", "", {"url": "https://c.example"})
        store.update(a["id"], "A", "REST API", "changed", {"url": "https://a.example"})

    def test_legacy_records_are_migrated(self):
        self.path.write_text(json.dumps([
            {"id": "custom_old1", "name": "Ledger", "category": "Databases",
             "description": "d", "database_type": "PostgreSQL",
             "database_url": "postgresql://h/db"},
            {"id": "custom_old2", "name": "Billing", "category": "APIs",
             "description": "", "endpoint": "https://b.example/v1", "method": "POST",
             "auth_type": "Bearer token", "auth_value": "abc", "headers": "", "body": ""},
        ]), encoding="utf-8")
        items = {i["name"]: i for i in IntegrationStore(self.path).items()}
        self.assertEqual(items["Ledger"]["type"], "Database")
        self.assertEqual(items["Ledger"]["config"]["connection"], "postgresql://h/db")
        self.assertEqual(items["Billing"]["type"], "REST API")
        self.assertEqual(items["Billing"]["config"]["token"], "abc")
        self.assertEqual(items["Billing"]["id"], "custom_old2")

    def test_corrupt_file_is_kept_as_backup(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(IntegrationStore(self.path).items(), [])
        self.assertTrue(self.path.with_suffix(".json.bak").exists())

    def test_no_online_plugins_ship_with_the_app(self):
        self.assertEqual(ONLINE_PLUGINS, [])
        path = Path(self.dir.name) / "plugins.json"
        path.write_text(json.dumps(["plugin_gmail", "bogus"]), encoding="utf-8")
        self.assertEqual(InstalledPlugins(path).keys(), set())
        with self.assertRaises(KeyError):
            InstalledPlugins(path).set_installed("bogus", True)


class CatalogSyncTests(unittest.TestCase):
    def tearDown(self):
        sync_catalog([], set())

    def test_custom_becomes_a_node(self):
        record = {"id": "custom_x1", "name": "Orders hook", "type": "Webhook",
                  "description": "", "config": {"direction": "Incoming (trigger)", "path": "/o"}}
        sync_catalog([record], set())
        self.assertTrue(CATALOG["custom_x1"].trigger)
        self.assertEqual(CATALOG["custom_x1"].actions, ("Receive event",))
        self.assertEqual(CATALOG["custom_x1"].category, "Custom")

    def test_remove_takes_nodes_out_of_the_catalog(self):
        sync_catalog([{"id": "custom_y", "name": "Y", "type": "Custom", "description": "",
                       "config": {"url": "https://y.example.test"}}], set())
        self.assertIn("custom_y", CATALOG)
        sync_catalog([], set())
        self.assertNotIn("custom_y", CATALOG)

    def test_sync_never_touches_builtin_items(self):
        before = {k for k, v in CATALOG.items() if not v.dynamic}
        sync_catalog([], set())
        self.assertTrue(before <= set(CATALOG))
        self.assertTrue(all(CATALOG[k].core for k in before))

    def test_ai_provider_and_messaging_types_are_custom(self):
        from app.services import ai
        from app.agents import channels
        records = [
            {"id": "custom_ai", "name": "Claude", "type": "AI provider", "description": "",
             "config": {"api_format": "Anthropic Messages", "url": "https://api.anthropic.com",
                        "model": "m", "api_key": "k"}},
            {"id": "custom_wa", "name": "WhatsApp", "type": "Messaging channel", "description": "",
             "config": {"service": "WhatsApp", "direction": "Both", "url": "https://w.example.test/send"}},
            {"id": "custom_any", "name": "Anything", "type": "Custom", "description": "",
             "config": {"url": "https://a.example.test", "extra": "{\"x\": 1}"}},
        ]
        sync_catalog(records, set())
        self.assertEqual(ai.provider_choices(), [("Claude", "custom_ai")])
        self.assertEqual(channels.messaging_choices(), [("WhatsApp", "custom_wa")])
        self.assertEqual(CATALOG["custom_any"].kind, "Custom")
        sync_catalog([], set())
        self.assertEqual(ai.provider_choices(), [])
        self.assertEqual(channels.messaging_choices(), [])

    def test_every_type_accepts_extra_json_and_rejects_bad_json(self):
        for name in ("AI provider", "Messaging channel", "Custom", "REST API", "Database"):
            self.assertIn("extra", [f.key for f in INTEGRATION_TYPES[name].fields], name)
        errors = validate_integration("Custom", "N", {"auth": "None", "extra": "[1]"})
        self.assertIn("extra", errors)

    def test_mcp_servers_use_the_plug_icon_and_online_apps_group(self):
        record = {"id": "custom_m1", "name": "Docs server", "type": "MCP server",
                  "description": "", "config": {"connection": "Server URL", "url": "https://m.example.test/mcp"}}
        sync_catalog([record], set())
        self.assertEqual(CATALOG["custom_m1"].glyph, "plug")
        self.assertEqual(INTEGRATION_TYPES["MCP server"].category, "Online apps")

    def test_outgoing_webhook_action(self):
        self.assertEqual(actions_for("Webhook", {"direction": "Outgoing (action)"}), ("Send event",))

    def test_a_ready_mailbox_and_whatsapp_become_nodes(self):
        class Config:
            mail_provider = "Gmail"
            imap_user = "office@acme.test"
            whatsapp_phone_id = "123"
            can_send_email = True
            can_receive_email = True
            can_use_whatsapp = True
            can_use_custom_messaging = False

        from app.services import node_config
        sync_catalog([], set(), channel_config=Config())
        self.assertIn("project_email", CATALOG)
        self.assertEqual(CATALOG["project_email"].name, "Gmail")
        self.assertEqual(CATALOG["project_email"].actions, ("Send email", "Read mailbox"))
        self.assertEqual(node_config.profile_for("project_email"), "channel_email")
        self.assertEqual(node_config.default_config("project_email")["action"], "Send email")
        self.assertIn("project_whatsapp", CATALOG)
        self.assertEqual(CATALOG["project_whatsapp"].actions, ("Send message",))
        self.assertEqual(node_config.profile_for("project_whatsapp"), "channel_message")

    def test_no_channel_nodes_without_a_ready_channel(self):
        class Config:
            mail_provider = "Gmail"
            imap_user = "office@acme.test"
            whatsapp_phone_id = ""
            can_send_email = True
            can_receive_email = False
            can_use_whatsapp = False
            can_use_custom_messaging = False

        sync_catalog([], set(), channel_config=Config())
        self.assertNotIn("project_email", CATALOG)
        self.assertNotIn("project_whatsapp", CATALOG)


if __name__ == "__main__":
    unittest.main()
