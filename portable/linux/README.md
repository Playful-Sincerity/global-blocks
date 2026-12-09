# Global Blocks on Linux

This experimental, read-only FUSE mount presents each document as a UTF-8 text file. Each open resolves the current revision and holds those bytes until close. The mount has no write path. Use the portable engine to commit edits. A file copied from the mount is ordinary detached text.

Run from the repository root on Linux with Python 3.11+, libfuse 2, the `fusermount` helper, and fusepy. Debian Bookworm packages these as `fuse` and `python3-fusepy`.

```sh
python3 -m portable.linux.smoke
```

The check uses a disposable store. It mounts an empty directory, uses `cat`, `grep`, and `cp` on the mount, then commits an update from another process while a file descriptor stays open. It checks that a new open reads the new bytes, while the held descriptor and the detached copy keep the earlier bytes. The smoke check fails when a mount cannot be established.

To run inside a Linux Docker environment that exposes FUSE, build from the repository root.

```sh
docker build -f portable/linux/Dockerfile -t global-blocks-fuse-proof .
docker run --rm --network none --cap-add SYS_ADMIN --device /dev/fuse global-blocks-fuse-proof
```

The process needs permission to use `/dev/fuse` and mount within the container. On Docker Desktop these commands test ordinary reads inside the Linux guest.

To mount an existing store in the foreground, use an empty directory and run the following command. Unmount with `fusermount -u` from a second terminal.

```sh
python3 -m portable.linux.mount /path/to/store.sqlite3 /path/to/empty-dir
```

Filenames use percent-encoded document IDs with a `.txt` suffix. IDs that would exceed Linux's component limit use a hash. The adapter uses direct I/O for independent snapshots and verifies regular synchronous reads and positional reads. Memory-mapped and asynchronous I/O behavior is outside this proof.
