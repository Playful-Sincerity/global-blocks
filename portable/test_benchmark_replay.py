"""Replay the synthetic decisions and freshness cases without a model or network."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from portable.engine import Ref, Store
from portable.prewrite_lookup import lookup
from portable.research.benchmark.authority import replay
from portable.research.benchmark.incremental import indexed, install, refresh, update_index


class BenchmarkReplayTests(unittest.TestCase):
    def test_two_revisions_match_recorded_authority_and_withheld_evidence(self):
        root = Path(__file__).parent / "research" / "benchmark"
        for mode, filename in (("full", "authority-replay.json"), ("masked", "authority-masked-replay.json")):
            with self.subTest(mode=mode):
                response = json.loads((root / f"jev-{mode}.json").read_text())["response"]
                choices = {case: value["choice"] for case, value in response["answers"].items()}
                self.assertEqual(replay(choices), json.loads((root / filename).read_text()))

    def test_new_and_revised_sources_are_findable_before_index_refresh(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "store.sqlite"
            store = Store(path)
            original = "blk_" + "A" * 26
            duplicate = "blk_" + "B" * 26
            before, after = "Noon noon", "!!!"
            store.create_block(original, before)
            store.create_document("guide", [Ref(original)])
            install(path)
            self.assertEqual(update_index(path), 1)
            view = store.open("guide")
            store.save(view.token, view.text.replace(before, after), "change")
            store.create_block(duplicate, after)
            # A partial index refresh which never commits must not remove either dirty ID.
            with closing(sqlite3.connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                self.assertEqual(refresh(db, 1), 1)
                db.rollback()
            for passage in (after, before, "Midday midday"):
                self.assertEqual(indexed(path, passage), lookup(path, passage))
            self.assertEqual([item["id"] for item in indexed(path, after)["candidates"]], [original, duplicate])
            self.assertEqual(update_index(path), 2)
            self.assertEqual(indexed(path, after), lookup(path, after))
