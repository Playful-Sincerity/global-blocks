"""Mount a fresh fixture and verify ordinary Linux reads across a store update."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from portable.engine import Ref, Store, Text, snapshot

BLOCK = "blk_" + "0" * 26
OLD = "initial shared content — π\n" + "0123456789\n" * 5200
NEW = "updated shared content — λ\n"
PREFIX = "local intro\n"
SUFFIX = "\nlocal ending\n"
PROOF = "notes.md"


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


@contextmanager
def mounted(store_path, mountpoint, fusermount, *options, module="portable.linux.mount"):
    server = subprocess.Popen([
        sys.executable, "-m", module, store_path, mountpoint, *options,
    ])
    try:
        wait_until_mounted(mountpoint, server)
        yield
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
    assert not (mountpoint / PROOF).exists()


def verify_snapshot(path, version, body):
    copied = path.read_bytes()
    text = copied.decode("utf-8")
    block, = snapshot.decode(text)
    assert block.metadata["id"] == BLOCK
    assert block.metadata["version"] == version
    assert block.metadata["origin"] == PROOF
    assert block.metadata["hash"] == snapshot.digest(body)
    assert block.body == body
    assert snapshot.plain_export(text).encode() == (PREFIX + body + SUFFIX).encode()
    return copied


def verify_reads(path, connected, directory, store_path):
    expected_old = (PREFIX + OLD + SUFFIX).encode()
    expected_new = (PREFIX + NEW + SUFFIX).encode()
    assert os.statvfs(path).f_flag & os.ST_RDONLY
    assert path.stat().st_size == len(expected_old)
    assert run("cat", path, capture_output=True).stdout == expected_old
    assert run("grep", "-F", "initial shared content", path, capture_output=True).stdout
    detached = directory / "detached.txt"
    run("cp", path, detached)
    assert detached.read_bytes() == expected_old
    connected_copy = directory / "connected-v1.md"
    run("cp", connected, connected_copy)
    copied_v1 = verify_snapshot(connected_copy, 1, OLD)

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
    connected_update = directory / "connected-v2.md"
    run("cp", connected, connected_update)
    verify_snapshot(connected_update, 2, NEW)
    assert connected_copy.read_bytes() == copied_v1

    try:
        with path.open("ab"):
            pass
    except OSError as error:
        assert error.errno == errno.EROFS, error
    else:
        raise AssertionError("the mount accepted a write handle")
    print("Verified mounted cat, grep, cp, detached bytes, connected revisions, and a held descriptor.")


def main(module="portable.linux.mount"):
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
        connectedpoint = directory / "connected"
        mountpoint.mkdir()
        connectedpoint.mkdir()
        store_path = directory / "store.sqlite3"
        store = Store(store_path)
        store.create_block(BLOCK, OLD)
        store.create_document(PROOF, [Text(PREFIX), Ref(BLOCK), Text(SUFFIX)])
        store.create_document("editor", [Ref(BLOCK)])
        store.create_document("nested/note.md", [Text("unsafe name\n")])
        store.create_document("..", [Text("reserved name\n")])
        store.create_document("@id-..", [Text("escape prefix\n")])
        path = mountpoint / PROOF
        assert not path.exists()

        with mounted(store_path, mountpoint, fusermount, module=module), mounted(
            store_path, connectedpoint, fusermount, "--connected", module=module
        ):
            assert set(os.listdir(mountpoint)) == {
                PROOF, "editor", "@id-nested%2Fnote.md", "@id-..", "@id-%40id-..",
            }
            assert (mountpoint / "@id-nested%2Fnote.md").read_bytes() == b"unsafe name\n"
            assert (mountpoint / "@id-..").read_bytes() == b"reserved name\n"
            assert (mountpoint / "@id-%40id-..").read_bytes() == b"escape prefix\n"
            verify_reads(path, connectedpoint / PROOF, directory, store_path)
        verify_snapshot(directory / "connected-v1.md", 1, OLD)


if __name__ == "__main__":
    main()
