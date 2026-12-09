# Global Blocks on Linux

This experimental, read-only FUSE mount presents each document as a UTF-8 text file. Each open resolves the current revision and holds those bytes until close. Use the portable engine to commit edits. By default a file copied from the mount is ordinary detached text. Mount with `--connected` to expose portable snapshot envelopes carrying block identity, origin, revision, and content digest. A connected copy keeps the captured metadata and readable block content when taken offline.

Run from the repository root on Linux with Python 3.11+, libfuse 2, the `fusermount` helper, and fusepy. Debian Bookworm packages these as `fuse` and `python3-fusepy`.

```sh
python3 -m portable.linux.smoke
```

The check uses a disposable store and mounts both projections. It runs `cat`, `grep`, and `cp` on the mounted files, then commits an update from another process while a file descriptor stays open. A new open sees the new bytes, and the held descriptor and detached copy keep the earlier bytes. Connected copies taken before and after the update carry their respective revisions. The check fails when either mount cannot be established.

To run inside a Linux Docker environment that exposes FUSE, build from the repository root.

```sh
docker build -f portable/linux/Dockerfile -t global-blocks-fuse-proof .
docker run --rm --network none --cap-add SYS_ADMIN --device /dev/fuse global-blocks-fuse-proof
```

The process needs permission to use `/dev/fuse` and mount within the container. On Docker Desktop these commands test ordinary reads inside the Linux guest.

To mount an existing store in the foreground, use an empty directory and run the following command. Unmount with `fusermount -u` from a second terminal.

```sh
python3 -m portable.linux.mount /path/to/store.sqlite3 /path/to/empty-dir
python3 -m portable.linux.mount --connected /path/to/store.sqlite3 /path/to/other-empty-dir
```

Both projections are flat folders. An ordinary document ID such as `notes.md` keeps its filename. IDs containing a slash, backslash, or nonprintable characters, and IDs reserved by the mount (`.`, `..`, or a leading `@`) use a percent-encoded name prefixed with `@id-`. Names that exceed 255 UTF-8 bytes use `@sha256-` followed by a digest of the ID. The adapter uses direct I/O for independent snapshots and exercises regular synchronous reads and positional reads. Memory-mapped and asynchronous I/O behavior is outside this proof.

## Writable editing experiment

The writable adapter accepts a connected Markdown buffer with its original edit header. It stages each save in an owner-only directory. When an edit cannot be attributed safely, the filesystem reports a conflict and retains the submitted bytes there. Reopen the managed file for its latest editing base. The mount exposes the documents present at startup.

```sh
docker run --rm --network none --cap-drop ALL --cap-add SYS_ADMIN --device /dev/fuse global-blocks-fuse-proof python3 -m portable.linux.edit_smoke
```

To use it on a Linux test store, create an empty mount directory and a separate private recovery directory. The existing user must own the recovery directory.

```sh
mkdir example-mount
mkdir -m 700 example-recovery
python3 -m portable.linux.edit_mount example/blocks.sqlite example-mount example-recovery
```

GNU ed exercises in-place writes. GNU sed with `-i` exercises temporary-file replacement. The smoke test also attempts a stale rename, removes the editor's temporary file, and verifies the retained proposal. Direct layout truncation without an editing handle, renaming the canonical file away, nesting folders and changing file ownership are outside this experiment. A mount interruption can leave staging files for manual inspection.
