"""Verify snapshot recovery and ordinary offline ZIP reads."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from .backup import DATABASE_MEMBER, FORMAT, create_backup
from .engine import Ref, Store, Text


BLOCK = "blk_" + "A" * 26
LIVE = "../outside/café.md"
PINNED = "pinned"
BASE = "Version 1. 👩‍💻\r\n"
NEW = "Version 2. café\n"
AFTER_BACKUP = "Version 3. 🍊\n"


class BackupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.store = Store(self.source / "live.sqlite")
        self.store.create_block(BLOCK, BASE)
        self.store.create_document(LIVE, [Text("Local prose\n"), Ref(BLOCK)])
        self.store.create_document(PINNED, [Ref(BLOCK, 1)])
        self.view = self.store.open(LIVE)
        self.edited = self.view.text.replace(BASE, NEW)
        self.receipt = self.store.save(self.view.token, self.edited, "update-2")
        self.zip_path = self.root / "archive.zip"

    def test_backup_recovers_ids_history_pins_receipt_and_exact_offline_bytes(self):
        expected = {identity: self.store.render(identity).encode("utf-8")
                    for identity in self.store.list_documents()}
        # Advance the live source on the first backup render, after the online
        # SQLite image has been captured, to verify there is no mixed generation.
        original_render = Store.render
        advanced = False

        def concurrent_source_change(store, identity, *, plain=False):
            nonlocal advanced
            if not advanced:
                advanced = True
                view = self.store.open(LIVE)
                self.store.save(view.token, view.text.replace(NEW, AFTER_BACKUP), "update-3")
            return original_render(store, identity, plain=plain)

        with patch.object(Store, "render", concurrent_source_change):
            create_backup(self.store.path, self.zip_path)
        self.assertEqual(self.store.read_block(BLOCK), (3, AFTER_BACKUP))
        if os.name == "nt":
            # Query Windows ACLs directly. st_mode carries no DACL information.
            check = ("$ErrorActionPreference='Stop'; $a=[System.IO.File]::GetAccessControl($env:GB_TEST_ARCHIVE); "
                     "$u=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
                     "$r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])); "
                     "if (!$a.AreAccessRulesProtected -or $r.Count -ne 1 -or "
                     "$r[0].IdentityReference.Value -ne $u -or $r[0].AccessControlType -ne 'Allow') {throw ('Unexpected backup DACL: ' + $a.GetSecurityDescriptorSddlForm('Access'))}")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
                           env={**os.environ, "GB_TEST_ARCHIVE": str(self.zip_path)}, check=True)
        else:
            self.assertEqual(stat.S_IMODE(self.zip_path.stat().st_mode), 0o600)

        shutil.rmtree(self.source)
        recovered_root = self.root / "recovered"
        recovered_root.mkdir(mode=0o700)
        with ZipFile(self.zip_path) as reader:
            manifest = json.loads(reader.read("manifest.json"))
            self.assertEqual(manifest["format"], FORMAT)
            self.assertEqual(manifest["database"], DATABASE_MEMBER)
            self.assertEqual(reader.namelist(),
                             ["manifest.json", DATABASE_MEMBER, "documents/000001.md", "documents/000002.md"])
            self.assertEqual({doc: reader.read(member) for member, doc in manifest["documents"].items()}, expected)
            recovered_path = Path(reader.extract(DATABASE_MEMBER, recovered_root))

        recovered = Store(recovered_path)
        self.assertEqual(recovered.list_documents(), [LIVE, PINNED])
        self.assertEqual(recovered.read_block(BLOCK), (2, NEW))
        self.assertEqual(recovered.read_block(BLOCK, 1), (1, BASE))
        self.assertEqual(recovered.render(LIVE, plain=True), "Local prose\n" + NEW)
        self.assertEqual(recovered.render(PINNED, plain=True), BASE)
        self.assertEqual(recovered.save(self.view.token, self.edited, "update-2"), self.receipt)
        with self.assertRaises(KeyError):
            recovered.read_block(BLOCK, 3)

    def test_existing_destination_and_missing_source_are_refused(self):
        self.zip_path.write_bytes(b"prior backup")
        with self.assertRaises(FileExistsError):
            create_backup(self.store.path, self.zip_path)
        self.assertEqual(self.zip_path.read_bytes(), b"prior backup")
        self.zip_path.unlink()

        missing_store = self.root / "missing.sqlite"
        with self.assertRaises(sqlite3.Error):
            create_backup(missing_store, self.zip_path)
        self.assertFalse(missing_store.exists())
        self.assertFalse(self.zip_path.exists())

    def test_racing_destination_is_preserved(self):
        real_link = os.link

        def racing_link(source, destination):
            Path(destination).write_bytes(b"another publisher")
            real_link(source, destination)

        with patch("portable.backup.os.link", racing_link):
            with self.assertRaises(FileExistsError):
                create_backup(self.store.path, self.zip_path)
        self.assertEqual(self.zip_path.read_bytes(), b"another publisher")
        self.assertEqual(list(self.root.glob(".gb-private-backup-*")), [])

    def test_backup_captures_a_live_wal_as_one_database_file(self):
        with closing(sqlite3.connect(self.store.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode = WAL").fetchone(), ("wal",))
            connection.execute("BEGIN")
            connection.execute("SELECT COUNT(*) FROM documents").fetchone()
            self.store.create_document("in-wal", [Text("Uncheckpointed document")])
            self.assertGreater(Path(f"{self.store.path}-wal").stat().st_size, 0)
            create_backup(self.store.path, self.zip_path)

        with ZipFile(self.zip_path) as reader:
            self.assertNotIn(f"{DATABASE_MEMBER}-wal", reader.namelist())
            recovered = Store(reader.extract(DATABASE_MEMBER, self.root))
        self.assertEqual(recovered.render("in-wal"), "Uncheckpointed document")


if __name__ == "__main__":
    unittest.main()
