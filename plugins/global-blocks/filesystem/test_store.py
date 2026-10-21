"""Real subprocess tests; every process gets its own explicit temporary store."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ID = "blk_" + "A" * 26


def seed(home, body="original"):
    directory = Path(home) / "blocks" / ID
    (directory / "versions").mkdir(parents=True)
    (directory / "versions/v0001.md").write_bytes(body.encode("utf-8"))
    h = hashlib.sha256(body.encode("utf-8")).hexdigest()
    meta = dict(id=ID, n=1, hash=h, origin="test", title="topic", confidence=.8,
                hash_scheme="chain-v1", chain=hashlib.sha256(h.encode()).hexdigest())
    (directory / "meta.json").write_text(json.dumps(meta))
    return directory, h


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory, self.h = seed(self.tmp.name)
        self.env = dict(os.environ, GLOBAL_BLOCKS_HOME=self.tmp.name, GLOBAL_BLOCKS_ROOTS="")

    def run_code(self, code, env=None):
        result = subprocess.run([sys.executable, "-c", code], cwd=HERE,
                                env=self.env if env is None else env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_explicit_home(self):
        env = self.env.copy()
        env.pop("GLOBAL_BLOCKS_HOME")
        result = subprocess.run([sys.executable, "-c", "import store"], cwd=HERE, env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Explicit GLOBAL_BLOCKS_HOME", result.stderr)

    def test_exact_content_and_history(self):
        body = " é 👩‍💻\r\n" + "x" * 20000 + "\n\n"
        self.run_code(f"""
import store
s = store.supersede({ID!r}, {body!r}, 1, {self.h!r})
assert s['content'] == {body!r} and s['version'] == 2
assert store.read_snapshot({ID!r})['content'] == {body!r}
old = store.read_snapshot({ID!r}, 1)
assert old['content'] == 'original' and old['provenance'] is None
assert old['provenance_scope'] == 'historical-provenance-unavailable'
assert not store.supersede({ID!r}, {body!r}, 2, s['hash'])['changed']
""")
        self.assertEqual(len(list((self.directory / "versions").iterdir())), 2)

    def test_race_one_winner(self):
        code = f"""
import store, sys
sys.stdout.write('ready\\n'); sys.stdout.flush(); sys.stdin.readline()
try:
    store.supersede({ID!r}, sys.argv[1], 1, {self.h!r})
    print('win')
except store.Conflict:
    print('conflict')
"""
        procs = [subprocess.Popen([sys.executable, "-c", code, value], cwd=HERE, env=self.env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True) for value in ("first", "second")]
        for proc in procs:
            self.assertEqual(proc.stdout.readline().strip(), "ready")
        for proc in procs:
            proc.stdin.write("go\n"); proc.stdin.flush()
        outcomes = []
        for proc in procs:
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            outcomes.append(out.strip())
        self.assertEqual(sorted(outcomes), ["conflict", "win"])
        self.assertEqual(json.loads((self.directory / "meta.json").read_text())["n"], 2)
        self.assertEqual(len(list((self.directory / "versions").iterdir())), 2)

    def test_tamper_refuses_without_new_version(self):
        (self.directory / "versions/v0001.md").write_text("tampered")
        self.run_code(f"""
import store
try: store.supersede({ID!r}, 'update', 1, {self.h!r})
except store.StoreError as e: assert 'integrity' in str(e)
else: raise AssertionError('accepted tamper')
""")
        self.assertFalse((self.directory / "versions/v0002.md").exists())

    def test_orphan_read_and_write(self):
        orphan = self.directory / "versions/v0002.md"
        orphan.write_text("orphan")
        self.run_code(f"""
import store
assert store.read_snapshot({ID!r})['content'] == 'original'
try: store.supersede({ID!r}, 'update', 1, {self.h!r})
except store.RecoveryRequired: pass
else: raise AssertionError('overwrote orphan')
""")
        self.assertEqual(orphan.read_text(), "orphan")

    def test_metadata_identity(self):
        path = self.directory / "meta.json"
        meta = json.loads(path.read_text()); meta["id"] = "blk_" + "B" * 26
        path.write_text(json.dumps(meta))
        self.run_code(f"""
import store
try: store.read_snapshot({ID!r})
except store.StoreError: pass
else: raise AssertionError('accepted wrong identity')
""")


if __name__ == "__main__":
    unittest.main()
