"""Exercise unmodified ed and sed, stale offline saves and retained recovery bytes."""
import errno
import os
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from portable.engine import Ref, Store, Text
from portable.linux.smoke import wait_until_mounted


def check(directory):
    store = Store(directory / "store.sqlite")
    block = "blk_" + "A" * 26
    store.create_block(block, "Launch Thursday.")
    for name, reference in (("notes.md", Ref(block)), ("brief.md", Ref(block)),
                            ("approved.md", Ref(block, 1))):
        store.create_document(name, (Text("Local notes\n"), reference, Text("\n")))
    mount = directory / "mount"
    recovery = directory / "recovery"
    mount.mkdir()
    recovery.mkdir(mode=0o700)
    server = subprocess.Popen([sys.executable, "-m", "portable.linux.edit_mount",
                               store.path, mount, recovery])
    try:
        wait_until_mounted(mount, server)
        notes = mount / "notes.md"
        brief = mount / "brief.md"
        original = brief.read_bytes()
        assert brief.read_bytes() == original
        with closing(sqlite3.connect(store.path)) as db:
            assert db.execute("SELECT COUNT(*) FROM edit_bases").fetchone() == (0,)

        with brief.open("rb", buffering=0) as held:
            subprocess.run(["sed", "-i", "s/Launch Thursday/Launch Friday/", notes],
                           check=True, timeout=15)
            assert store.read_block(block) == (2, "Launch Friday.")
            assert held.read() == original
        assert b"Launch Friday." in brief.read_bytes()
        assert b"Launch Thursday." in (mount / "approved.md").read_bytes()
        print("PASS sed replacement advanced both live documents and preserved the pin and held reader.")

        subprocess.run(["ed", "-s", brief], input=b"/Launch Friday/s/Friday/Saturday/\nw\nq\n",
                       check=True, timeout=15)
        assert store.read_block(block) == (3, "Launch Saturday.")
        assert b"Launch Saturday." in notes.read_bytes()
        print("PASS ed in-place save advanced the same shared block through the mount.")

        proposal = original.replace(b"Launch Thursday", b"Launch Monday")
        temporary = mount / "proposal.tmp"
        temporary.write_bytes(proposal)
        try:
            os.replace(temporary, brief)
        except OSError as error:
            assert error.errno == errno.ESTALE, error
        else:
            raise AssertionError("a stale rename was accepted")
        temporary.unlink()
        assert any(path.read_bytes() == proposal for path in recovery.glob("conflict-*.md"))
        assert store.read_block(block) == (3, "Launch Saturday.")
        print("PASS stale rename returned ESTALE and preserved exact bytes after editor cleanup.")

        # A second kernel attempt may replay a failed callback. Preserve one exact proposal.
        recovered = list(recovery.glob("conflict-*.md"))
        assert len(recovered) == 1 and recovered[0].read_bytes() == proposal
        bad = b"plain bytes with no editing base\n"
        try:
            brief.write_bytes(bad)
        except OSError as error:
            assert error.errno == errno.ESTALE, error
        else:
            raise AssertionError("an unattributable direct write was accepted")
        assert any(path.read_bytes() == bad for path in recovery.glob("conflict-*.md"))
        assert b"Launch Saturday." in brief.read_bytes()
        print("PASS unattributable direct save failed and its exact bytes survived close.")

        saved = notes.read_bytes().replace(b"Local notes", b"My notes")
        for _ in range(2):
            with notes.open("wb") as out:
                out.write(saved)
        assert store.render("notes.md", plain=True).startswith("My notes\n")
        assert store.read_block(block)[0] == 3
        assert store.preview_edit("notes.md").revision == 2
        print("PASS identical retry returned success and changed the document layout only once.")
    finally:
        if mount.is_mount():
            subprocess.run(["fusermount", "-u", mount], check=True, timeout=10)
        if server.poll() is None:
            server.terminate()
        server.wait(timeout=10)


def main():
    if not __debug__ or not shutil.which("ed"):
        raise SystemExit("Run without -O and install ed")
    with TemporaryDirectory() as directory:
        check(Path(directory))


if __name__ == "__main__":
    main()
