import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portable.engine import Conflict, Ref, Store, Text


class MountedSaveTests(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.store = Store(Path(self.scratch.name) / "store.sqlite")
        self.block = "blk_" + "B" * 26
        self.store.create_block(self.block, "original")
        for name in ["first", "second"]:
            self.store.create_document(name, [Text("prose\n"), Ref(self.block)])

    def test_read_has_no_side_effect_and_cross_document_header_is_rejected(self):
        first = self.store.preview_edit("first")
        self.assertEqual(first, self.store.preview_edit("first"))
        with self.assertRaises(Conflict):
            self.store.publish_edit("second", first.token, first.text)
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM edit_bases").fetchone()[0], 0)

    def test_stale_after_remote_edit_and_committed_retry_after_restart(self):
        first = self.store.preview_edit("first")
        second = self.store.preview_edit("second")
        edit = first.text.replace("original", "friday")
        receipt = self.store.publish_edit("first", first.token, edit)
        retry_store = Store(self.store.path)
        with self.assertRaises(Conflict):
            retry_store.publish_edit("second", second.token, second.text.replace("original", "monday"))
        self.assertEqual(retry_store.publish_edit("first", first.token, edit), receipt)
        self.assertEqual(retry_store.read_block(self.block), (2, "friday"))
        with self.assertRaises(Conflict):
            retry_store.publish_edit("second", first.token, edit)

    def test_prose_returning_to_earlier_bytes_does_not_revive_an_unpublished_base(self):
        first = self.store.preview_edit("first")
        for before, after in [("prose", "new"), ("new", "prose")]:
            view = self.store.open("first")
            self.store.save(view.token, view.text.replace(before, after), after)
        again = self.store.preview_edit("first")
        self.assertEqual(again.text, first.text)
        self.assertNotEqual(again.token, first.token)
        with self.assertRaises(Conflict):
            self.store.publish_edit("first", first.token, first.text.replace("prose", "stale"))
