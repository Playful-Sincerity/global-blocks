"""Verify a public Gist update through ordinary reads inside a Linux mount."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from portable.engine import Ref, Store, Text, snapshot
from portable.hosted import fetch, ingest
from portable.linux.smoke import mounted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gist")
    parser.add_argument("first_commit")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        store = Store(root / "reader.sqlite")
        old = fetch(args.gist, args.first_commit)
        assert ingest(store, args.gist, old) == (1, "updated")
        occurrence, = snapshot.decode(old["files"]["brief.md"]["content"])
        store.create_document("brief.md", [Text("Linux observer\n"), Ref(occurrence.metadata["id"])])
        point = root / "mounted"
        point.mkdir()
        with mounted(store.path, point, shutil.which("fusermount")):
            target = point / "brief.md"
            before = subprocess.check_output(["cat", target])
            with target.open("rb") as earlier:
                watcher = subprocess.Popen([sys.executable, "-m", "portable.hosted", "watch",
                                            args.gist, store.path, "--interval", "5"])
                try:
                    deadline = time.monotonic() + 20
                    after = before
                    while after == before and time.monotonic() < deadline:
                        if watcher.poll() is not None:
                            raise RuntimeError("Watcher exited before publishing the revision")
                        time.sleep(0.1)
                        after = subprocess.check_output(["cat", target])
                finally:
                    watcher.terminate()
                    watcher.wait(timeout=5)
                assert before != after and earlier.read() == before
            assert b"Thursday" in before and b"Friday" in after
            print("HTTPS revisions v1 and v2 verified. Mounted cat advanced Thursday -> Friday. Held reader kept Thursday.")


if __name__ == "__main__":
    main()
