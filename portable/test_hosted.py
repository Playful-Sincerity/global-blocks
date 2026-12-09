import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portable.engine import Conflict, Store, snapshot
from portable.hosted import cached, ingest, inspect_download, pull


GIST = "a" * 32
KEY = "blk_" + "D" * 26


def version(rev, text, parent):
    block = dict(format="gb-hosted-trial-1", id=KEY, revision=rev, text=text,
                 digest=snapshot.digest(text), parent_digest=snapshot.digest(parent) if parent else None)
    return {"id": GIST, "files": {"block.json": {"content": json.dumps(block)},
                                 "brief.md": {"content": snapshot.encode(text, KEY, rev, "block.json")}}}


class HostedTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db = Path(t.name) / "mirror.sqlite"
        self.first = version(1, "Thursday", None)
        self.second = version(2, "Friday", "Thursday")
        self.second["history"] = [{"version":"2"*40}, {"version":"1"*40}]

    def test_bootstrap_catchup_replay_and_compare_frozen_edits(self):
        def serve(gist, commit=None):
            self.assertEqual(gist, GIST)
            return self.first if commit == "1"*40 else self.second
        self.assertEqual(pull(self.db, GIST, serve), (2,"updated"))
        self.assertEqual(pull(self.db, GIST, serve), (2,"current"))
        frozen = self.first["files"]["brief.md"]["content"]
        self.assertEqual(inspect_download(self.db, GIST, frozen)["state"], "can-refresh")
        dirty = frozen.replace("Thursday","Monday")
        result = inspect_download(self.db, GIST, dirty)
        self.assertEqual(result["state"], "review")
        self.assertEqual(result["proposal"], dirty)
        self.assertEqual(cached(self.db,GIST), (2,result["current"]))

    def test_bad_parent_and_changed_envelope_do_not_advance_source(self):
        store = Store(self.db)
        ingest(store, GIST, self.first)
        wrong = version(2,"Friday","not the base")
        with self.assertRaises(Conflict):
            ingest(store, GIST, wrong)
        self.second["files"]["brief.md"]["content"] += "\n"
        self.second["files"]["brief.md"]["content"] = self.second["files"]["brief.md"]["content"].replace("Friday","Sunday")
        with self.assertRaises(ValueError):
            ingest(store,GIST,self.second)
        self.assertEqual(store.read_block(KEY),(1,"Thursday"))
