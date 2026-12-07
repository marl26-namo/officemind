import json
import tempfile
import unittest
from pathlib import Path

from app.services.mcp import config_io as c
from app.services.mcp.clients import CustomPathStore, detect_clients, known_clients
from app.services.mcp.registry import SERVERS, get_server, server_entry


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.backups = self.dir / "backups"
        self.cfg = self.dir / "client" / "config.json"
        self.cfg.parent.mkdir()

    def test_invalid_json_reports_position_and_leaves_file(self):
        self.cfg.write_text('{"a": 1}')
        with self.assertRaises(c.ConfigError) as ctx:
            c.overwrite_config(self.cfg, '{"a": }', self.backups, "x")
        self.assertIn("line 1", str(ctx.exception))
        self.assertEqual(self.cfg.read_text(), '{"a": 1}')

    def test_top_level_must_be_object(self):
        with self.assertRaises(c.ConfigError):
            c.parse_config("[1, 2]")

    def test_overwrite_backs_up_and_reports_dropped_keys(self):
        self.cfg.write_text(json.dumps({"mcpServers": {"old": {}}, "theme": "dark"}))
        result = c.overwrite_config(self.cfg, '{"mcpServers": {"new": {"command": "x"}}}',
                                    self.backups, "client")
        self.assertEqual(json.loads(self.cfg.read_text()), {"mcpServers": {"new": {"command": "x"}}})
        self.assertEqual(result.dropped_keys, ["theme"])
        self.assertEqual(json.loads(result.backup.read_text())["theme"], "dark")

    def test_overwrite_creates_missing_file_and_folders(self):
        target = self.dir / "new" / "deep" / "mcp.json"
        result = c.overwrite_config(target, "{}", self.backups, "c")
        self.assertIsNone(result.backup)
        self.assertEqual(json.loads(target.read_text()), {})

    def test_merge_keeps_other_settings(self):
        self.cfg.write_text(json.dumps({"mcpServers": {"keep": {"command": "a"}}, "theme": "dark"}))
        c.merge_servers(self.cfg, '{"mcpServers": {"add": {"command": "b"}}}',
                        "mcpServers", self.backups, "client")
        data = json.loads(self.cfg.read_text())
        self.assertEqual(set(data["mcpServers"]), {"keep", "add"})
        self.assertEqual(data["theme"], "dark")

    def test_restore_backup(self):
        self.cfg.write_text('{"v": 1}')
        c.overwrite_config(self.cfg, '{"v": 2}', self.backups, "client")
        backup = c.list_backups(self.backups, "client")[0]
        c.restore_backup(backup, self.cfg, self.backups, "client")
        self.assertEqual(json.loads(self.cfg.read_text()), {"v": 1})

    def test_bom_file_is_readable(self):
        self.cfg.write_bytes(b"\xef\xbb\xbf" + b'{"a": 1}')
        self.assertEqual(c.parse_config(c.read_config(self.cfg)), {"a": 1})

    def test_insert_server(self):
        out = c.insert_server('{"mcpServers": {"x": {}}}', "mcpServers", "w", {"command": "p"})
        self.assertEqual(set(json.loads(out)["mcpServers"]), {"x", "w"})
        self.assertIn("servers", json.loads(c.insert_server("", "servers", "w", {})))

    def test_backup_rotation(self):
        self.cfg.write_text("{}")
        for _ in range(c.MAX_BACKUPS + 5):
            c.make_backup(self.cfg, self.backups, "client")
        self.assertEqual(len(c.list_backups(self.backups, "client")), c.MAX_BACKUPS)


class ClientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def test_only_installed_clients_are_listed(self):
        self.assertEqual(detect_clients(home=self.home), [])
        (self.home / ".cursor").mkdir()
        (self.home / ".claude.json").write_text("{}")
        ids = {d.id for d in detect_clients(home=self.home)}
        self.assertEqual(ids, {"cursor", "claude-code"})
        cursor = next(d for d in detect_clients(home=self.home) if d.id == "cursor")
        self.assertFalse(cursor.exists)

    def test_home_dir_alone_does_not_count_as_claude_code(self):
        self.assertNotIn("claude-code", {d.id for d in detect_clients(home=self.home)})

    def test_custom_path_added_and_deduplicated(self):
        custom = self.home / "mine.json"
        custom.write_text('{"servers": {}}')
        store = CustomPathStore(self.home / "custom.json")
        store.add(str(custom))
        store.add(str(custom))
        self.assertEqual(len(store.load()), 1)
        found = detect_clients(store.load(), home=self.home)
        self.assertEqual(found[0].servers_key, "servers")
        self.assertTrue(found[0].custom)
        store.remove(str(custom))
        self.assertEqual(store.load(), [])

    def test_vscode_uses_servers_key(self):
        self.assertEqual({s.id: s.servers_key for s in known_clients(self.home)}["vscode"], "servers")


class RegistryTests(unittest.TestCase):
    def test_word_server_entry(self):
        spec = get_server("word")
        entry = server_entry(spec, Path("/h"), python="py")
        self.assertEqual(entry["command"], "py")
        self.assertTrue(Path(entry["args"][0]).is_file())
        self.assertEqual(entry["env"]["OFFICEMIND_MCP_HOME"], str(Path("/h")))

    def test_future_servers_declared_but_not_implemented(self):
        self.assertEqual({s.id for s in SERVERS if not s.implemented}, {"excel", "powerpoint", "outlook"})


if __name__ == "__main__":
    unittest.main()
