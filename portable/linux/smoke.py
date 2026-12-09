"""Mount a fresh fixture and verify ordinary Linux reads across a store update."""

import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from portable.engine import Ref, Store, Text

BLOCK = "blk_" + "0" * 26
OLD = "initial shared content — π\n" + "0123456789\n" * 5200
NEW = "updated shared content — λ\n"
PREFIX = "local intro\n"
SUFFIX = "\nlocal ending\n"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=20, **kwargs)


def advance(store_path):
    store = Store(store_path)
    opened = store.open("editor")
    assert opened.text.count(OLD) == 1
    store.save(opened.token, opened.text.replace(OLD, NEW, 1), "linux-proof-update")


def wait_until_mounted(mountpoint, server):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"FUSE exited before mounting (status {server.returncode})")
        if mountpoint.is_mount():
            return
        time.sleep(0.1)
    raise RuntimeError("FUSE mount did not appear within 12 seconds")


def verify_reads(path, directory, store_path):
    expected_old = (PREFIX + OLD + SUFFIX).encode()
    expected_new = (PREFIX + NEW + SUFFIX).encode()
    assert os.statvfs(path).f_flag & os.ST_RDONLY
    assert path.stat().st_size == len(expected_old)
    assert run("cat", path, capture_output=True).stdout == expected_old
    assert run("grep", "-F", "initial shared content", path, capture_output=True).stdout
    detached = directory / "detached.txt"
    run("cp", path, detached)
    assert detached.read_bytes() == expected_old

    with path.open("rb", buffering=0) as old_reader:
        assert old_reader.read(12) == expected_old[:12]
        run(sys.executable, "-c",
            "import sys; from portable.linux.smoke import advance; advance(sys.argv[1])",
            store_path)
        assert path.stat().st_size == len(expected_new)
        assert run("cat", path, capture_output=True).stdout == expected_new
        assert run("grep", "-F", "updated shared content", path, capture_output=True).stdout
        assert old_reader.read() == expected_old[12:]
        tail_start = len(expected_old) - 20
        assert os.pread(old_reader.fileno(), 100, tail_start) == expected_old[tail_start:]
        assert os.pread(old_reader.fileno(), 4, len(expected_old)) == b""

    run("cp", path, directory / "updated.txt")
    assert (directory / "updated.txt").read_bytes() == expected_new
    assert detached.read_bytes() == expected_old

    try:
        with path.open("ab"):
            pass
    except OSError as error:
        assert error.errno == errno.EROFS, error
    else:
        raise AssertionError("the mount accepted a write handle")
    print("Verified mounted cat, grep, cp, detached bytes, read-only access, and a held descriptor.")


def main():
    if sys.platform != "linux" or not Path("/dev/fuse").is_char_device():
        raise SystemExit("Requires Linux with /dev/fuse exposed to the test process.")
    fusermount = shutil.which("fusermount")
    if not fusermount:
        raise SystemExit("Install the libfuse 2 mount helper (fusermount).")
    if not __debug__:
        raise SystemExit("Run the integration check without Python optimization.")

    with TemporaryDirectory(prefix="global-blocks-fuse-") as tmp:
        directory = Path(tmp)
        mountpoint = directory / "mounted"
        mountpoint.mkdir()
        store_path = directory / "store.sqlite3"
        store = Store(store_path)
        store.create_block(BLOCK, OLD)
        store.create_document("proof", [Text(PREFIX), Ref(BLOCK), Text(SUFFIX)])
        store.create_document("editor", [Ref(BLOCK)])
        path = mountpoint / "proof.txt"
        assert not path.exists()

        server = subprocess.Popen([
            sys.executable, "-m", "portable.linux.mount", store_path, mountpoint,
        ])
        try:
            wait_until_mounted(mountpoint, server)
            assert path.name in os.listdir(mountpoint)
            verify_reads(path, directory, store_path)
        finally:
            try:
                if mountpoint.is_mount():
                    run(fusermount, "-u", mountpoint)
            finally:
                if server.poll() is None:
                    server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
        assert not mountpoint.is_mount()
        assert not path.exists()


if __name__ == "__main__":
    main()
