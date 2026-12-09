"""Run the offline working-copy commands as separate processes."""

import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from portable.copy import BASE, PROPOSAL, RECEIPT
from portable.engine import Ref, Store, Text


BLOCK = "blk_" + "2" * 26


class OfflineCopyTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = self.root / "store.sqlite"
        self.work = self.root / "offline copy"
        self.store = Store(self.db)
        self.store.create_block(BLOCK, "Shared 🧭\r\n")
        self.store.create_document("a.md", (Text("Preamble\r\n"), Ref(BLOCK), Text("\r\nTail")))

    def cli(self, command, *args, db=None, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", "portable.copy", command, str(db or self.db), *map(str, args)],
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, expected, result.stderr.decode())
        return result

    def checkout_state(self, path):
        return {name: (path / name).read_bytes() for name in (BASE, PROPOSAL, RECEIPT)}

    def test_command_round_trips_exact_bytes_and_replays_receipt_without_rewriting_copy(self):
        self.cli("checkout", "a.md", self.work)
        initial = self.checkout_state(self.work)
        self.assertEqual(initial[BASE], initial[PROPOSAL])
        self.assertEqual(initial[BASE], self.cli("inspect", self.work, "current").stdout)
        self.assertTrue(initial[BASE].startswith(b"Preamble\r\n"))
        self.assertTrue(initial[BASE].endswith(b"\r\nTail"))
        self.cli("checkout", "a.md", self.work, expected=1)
        self.assertEqual(initial, self.checkout_state(self.work))

        new_bytes = initial[PROPOSAL].replace(b"Preamble", b"Heading").replace(b"Shared", b"Changed")
        (self.work / PROPOSAL).write_bytes(new_bytes)
        offline = self.checkout_state(self.work)
        first = self.cli("publish", self.work)
        second = self.cli("publish", self.work)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout),
                         {"document_id": "a.md", "revision": 2, "updated_block": [BLOCK, 2]})
        self.assertEqual(offline, self.checkout_state(self.work))
        self.assertEqual(self.store.render("a.md", plain=True), "Heading\r\nChanged 🧭\r\n\r\nTail")
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM saves").fetchone(), (1,))

    def test_stale_checkout_preserves_dirty_data_and_reapplication_uses_fresh_token(self):
        self.cli("checkout", "a.md", self.work)
        proposal = self.work / PROPOSAL
        proposal.write_bytes(proposal.read_bytes().replace(b"Tail", b"My offline text"))
        offline = self.checkout_state(self.work)

        live = self.store.open("a.md")
        edited = live.text.replace("Preamble", "Peer prose").replace("Shared", "Peer block")
        self.store.save(live.token, edited, "peer-save")

        failed = self.cli("publish", self.work, expected=3)
        self.assertIn(b"Document changed", failed.stderr)
        self.assertEqual(self.checkout_state(self.work), offline)
        self.assertEqual(self.cli("inspect", self.work, "base").stdout, offline[BASE])
        self.assertEqual(self.cli("inspect", self.work, "proposal").stdout, offline[PROPOSAL])
        current = self.cli("inspect", self.work, "current").stdout
        self.assertIn(b"Peer prose", current)
        self.assertIn(b"Peer block", current)

        fresh = self.root / "reapplied"
        self.cli("checkout", "a.md", fresh)
        (fresh / PROPOSAL).write_bytes(current.replace(b"Tail", b"My offline text"))
        self.cli("publish", fresh)
        self.assertEqual(self.store.render("a.md", plain=True),
                         "Peer prose\r\nPeer block 🧭\r\n\r\nMy offline text")
        self.assertEqual(self.checkout_state(self.work), offline)

    def test_invalid_utf8_and_wrong_store_do_not_modify_checkout_or_store(self):
        self.cli("checkout", "a.md", self.work)
        (self.work / PROPOSAL).write_bytes(b"\xff\x00\r\n")
        offline = self.checkout_state(self.work)
        self.cli("publish", self.work, expected=1)
        self.assertEqual(self.cli("inspect", self.work, "proposal").stdout, b"\xff\x00\r\n")
        other = self.root / "other.sqlite"
        Store(other)
        wrong = self.cli("publish", self.work, db=other, expected=1)
        self.assertIn(b"different store path", wrong.stderr)
        missing = self.root / "missing.sqlite"
        self.cli("publish", self.work, db=missing, expected=1)
        self.assertFalse(missing.exists())
        self.assertEqual(self.checkout_state(self.work), offline)
        self.assertEqual(self.store.open("a.md").revision, 1)


if __name__ == "__main__":
    unittest.main()
