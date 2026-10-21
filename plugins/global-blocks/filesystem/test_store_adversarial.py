"""Independent storage probes using fresh subprocesses and temporary stores only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
BLOCK_ID = "blk_" + "B" * 26


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class StoreAdversarial(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "blocks" / BLOCK_ID
        (self.directory / "versions").mkdir(parents=True)
        self.env = dict(os.environ, GLOBAL_BLOCKS_HOME=self.temp.name, GLOBAL_BLOCKS_ROOTS="")
        self.seed(["first"])

    def seed(self, bodies, chained=True, previous=None):
        for n, body in enumerate(bodies, 1):
            (self.directory / "versions" / f"v{n:04d}.md").write_bytes(body.encode("utf-8"))
        metadata = dict(id=BLOCK_ID, n=len(bodies), hash=sha(bodies[-1]), origin="independent fixture")
        if previous is not None:
            metadata["prev_hash"] = previous
        if chained:
            chain = sha(sha(bodies[0]))
            for body in bodies[1:]:
                chain = sha(chain + sha(body))
            metadata.update(hash_scheme="chain-v1", chain=chain)
        (self.directory / "meta.json").write_text(json.dumps(metadata))

    def run_code(self, code):
        result = subprocess.run([sys.executable, "-c", "import store\n" + code],
                                cwd=HERE, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_legacy_previous_commitment_checked_before_adoption(self):
        self.seed(["tampered history", "head"], chained=False, previous=sha("original history"))
        before = (self.directory / "meta.json").read_bytes()
        self.run_code(f"""
try:
    store.supersede({BLOCK_ID!r}, 'new', 2, {sha('head')!r})
except store.StoreError:
    pass
else:
    raise AssertionError('Committed new chain over history that violates prev_hash')
""")
        self.assertEqual((self.directory / "meta.json").read_bytes(), before)
        self.assertFalse((self.directory / "versions/v0003.md").exists())

    def test_stale_noop_still_conflicts(self):
        self.run_code(f"""
store.supersede({BLOCK_ID!r}, 'second', 1, {sha('first')!r})
try:
    store.supersede({BLOCK_ID!r}, 'second', 1, {sha('first')!r})
except store.Conflict:
    pass
else:
    raise AssertionError('Stale expected version accepted because content matched')
""")
        self.assertFalse((self.directory / "versions/v0003.md").exists())

    def test_failed_metadata_publish_preserves_orphan_and_head(self):
        self.run_code(f"""
from unittest.mock import patch
with patch.object(store.os, 'replace', side_effect=OSError('injected publication failure')):
    try:
        store.supersede({BLOCK_ID!r}, 'unpublished', 1, {sha('first')!r})
    except store.RecoveryRequired:
        pass
    else:
        raise AssertionError('Reported success after failed metadata publication')
assert store.read_snapshot({BLOCK_ID!r})['content'] == 'first'
try:
    store.supersede({BLOCK_ID!r}, 'retry', 1, {sha('first')!r})
except store.RecoveryRequired:
    pass
else:
    raise AssertionError('Overwrote unresolved orphan')
""")
        self.assertEqual((self.directory / "versions/v0002.md").read_text(), "unpublished")
        self.assertEqual(json.loads((self.directory / "meta.json").read_text())["n"], 1)

    def test_pending_metadata_blocks_noop(self):
        (self.directory / "meta.pending.review").write_text("unresolved transaction")
        self.run_code(f"""
try:
    store.supersede({BLOCK_ID!r}, 'first', 1, {sha('first')!r})
except store.RecoveryRequired:
    pass
else:
    raise AssertionError('Reported clean no-op despite pending transaction')
""")

    def test_uncommitted_orphan_is_not_readable_as_historical_version(self):
        (self.directory / "versions/v0002.md").write_text("orphan")
        self.run_code(f"""
try:
    store.read_snapshot({BLOCK_ID!r}, 2)
except store.StoreError:
    pass
else:
    raise AssertionError('Served uncommitted orphan as historical version')
""")


if __name__ == "__main__":
    unittest.main()
