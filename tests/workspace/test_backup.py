import tempfile
import unittest
import zipfile
import io
from pathlib import Path

from app.services import flows
from app.services.backup import (
    BackupError, create_backup, default_backup_name, prune_backups, read_backup_info,
    restore_backup,
)
from app.services.workspace import (
    FOLDERS, Workspace, WorkspaceExists, WrongPassword,
)

PASSWORD = "correct horse battery"


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "orgs"
        self.ws = Workspace.create(self.root, "FDH", PASSWORD)
        self.ws.save_flow("approval", flows.new_flow("Approval", agent_id="ag-1"))
        self.ws.save_flow("purchase", flows.new_flow("Purchase"))
        self.ws.write_json("integrations/connections.json",
                           [{"type": "Database", "connection": "postgresql://u:secret@db/x"}])
        (self.ws.path / "documents" / "note.txt").write_text("hello")
        self.out = Path(self.tmp.name) / "out"

    def backup(self):
        return create_backup(self.ws, self.out / default_backup_name(self.ws))

    def test_backup_file_is_opaque_and_has_simple_extension(self):
        path = self.backup()
        self.assertEqual(path.suffix, ".omb")
        blob = path.read_bytes()
        for secret in (b"secret", b"approval", b"purchase", b"ag-1", b"note.txt"):
            self.assertNotIn(secret, blob)
        info = read_backup_info(path)
        self.assertEqual(info["name"], "FDH")

    def test_restore_brings_back_everything_including_database_connection(self):
        path = self.backup()
        other = Path(self.tmp.name) / "new-computer"
        ws = restore_backup(path, PASSWORD, other)
        self.assertEqual(ws.path, other / "FDH")
        self.assertEqual(ws.flow_stems(), ["approval", "purchase"])
        self.assertEqual(ws.load_flow("approval")["links"]["agent_id"], "ag-1")
        self.assertIn("postgresql://u:secret@db/x",
                      ws.read_json("integrations/connections.json")[0]["connection"])
        self.assertEqual((ws.path / "documents" / "note.txt").read_text(), "hello")
        for folder in FOLDERS:
            self.assertTrue((ws.path / folder).is_dir(), folder)

    def test_wrong_password_restores_nothing(self):
        path = self.backup()
        other = Path(self.tmp.name) / "new-computer"
        with self.assertRaises(WrongPassword):
            restore_backup(path, "nope nope nope", other)
        self.assertFalse((other / "FDH").exists())

    def test_existing_workspace_needs_explicit_replace(self):
        path = self.backup()
        with self.assertRaises(WorkspaceExists):
            restore_backup(path, PASSWORD, self.root)
        self.ws.delete_flow("purchase")
        restored = restore_backup(path, PASSWORD, self.root, replace=True)
        self.assertEqual(restored.flow_stems(), ["approval", "purchase"])
        leftovers = [p.name for p in self.root.iterdir()]
        self.assertEqual(leftovers, ["FDH"])

    def test_backups_folder_is_not_inside_the_backup(self):
        create_backup(self.ws, self.ws.backups_dir / "first.omb")
        path = self.backup()
        ws = restore_backup(path, PASSWORD, Path(self.tmp.name) / "again")
        self.assertEqual(list(ws.backups_dir.iterdir()), [])

    def test_tampered_backup_is_refused(self):
        path = self.backup()
        data = bytearray(path.read_bytes())
        data[-5] ^= 0xFF
        path.write_bytes(bytes(data))
        with self.assertRaises(BackupError):
            restore_backup(path, PASSWORD, Path(self.tmp.name) / "again")

    def test_random_file_is_not_a_backup(self):
        junk = Path(self.tmp.name) / "junk.omb"
        junk.write_bytes(b"not a backup")
        with self.assertRaises(BackupError):
            read_backup_info(junk)

    def test_restore_beside_an_open_workspace_with_another_folder_name(self):
        path = self.backup()
        ws = restore_backup(path, PASSWORD, self.root, folder_name="FDH (restored)")
        self.assertEqual(ws.path.name, "FDH (restored)")
        self.assertEqual(ws.name, "FDH")
        self.assertTrue((self.root / "FDH").is_dir())

    def test_unsafe_archive_paths_are_refused(self):
        # Build a validly encrypted backup whose archive tries to escape the folder.
        import json, secrets
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from app.services.backup import MAGIC
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("workspace.json", "{}")
            archive.writestr("../escaped.txt", "bad")
        header = {"app": "OfficeMind", "kind": "backup", "version": 1,
                  "workspace_id": self.ws.id, "name": "Evil", "key": self.ws.header["key"]}
        head = json.dumps(header).encode()
        nonce = secrets.token_bytes(12)
        blob = MAGIC + len(head).to_bytes(4, "big") + head + nonce + AESGCM(
            self.ws.data_key).encrypt(nonce, buffer.getvalue(), head)
        evil = Path(self.tmp.name) / "evil.omb"
        evil.write_bytes(blob)
        target = Path(self.tmp.name) / "target"
        with self.assertRaises(BackupError):
            restore_backup(evil, PASSWORD, target)
        self.assertFalse((Path(self.tmp.name) / "escaped.txt").exists())
        self.assertFalse((target / "Evil").exists())

    def test_prune_keeps_newest(self):
        folder = self.ws.backups_dir
        import os, time
        for i in range(4):
            p = folder / f"b{i}.omb"
            p.write_bytes(b"x")
            os.utime(p, (time.time() + i, time.time() + i))
        prune_backups(folder, 2)
        self.assertEqual(sorted(p.name for p in folder.glob("*.omb")), ["b2.omb", "b3.omb"])


if __name__ == "__main__":
    unittest.main()
