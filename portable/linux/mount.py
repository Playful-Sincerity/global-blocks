"""Read-only Linux FUSE projection of the portable Global Blocks store."""

import argparse
import errno
import hashlib
import itertools
import os
from pathlib import Path
import stat
from urllib.parse import quote, unquote

# Debian renames the upstream module to avoid a clash with python3-fuse.
try:
    from fusepy import FUSE, FuseOSError, Operations
except ModuleNotFoundError as error:
    if error.name != "fusepy":
        raise
    from fuse import FUSE, FuseOSError, Operations

from portable.engine import Store


def filename(document_id):
    if (
        document_id in {".", ".."}
        or document_id.startswith("@")
        or "/" in document_id
        or "\\" in document_id
        or not document_id.isprintable()
    ):
        name = "@id-" + quote(document_id, safe="")
    else:
        name = document_id
    if len(name.encode("utf-8")) > 255:
        name = "@sha256-" + hashlib.sha256(document_id.encode("utf-8")).hexdigest()
    return name


class Documents(Operations):
    def __init__(self, store, *, connected=False):
        self.store = store
        self.connected = connected
        self.handles = {}
        self.next_handle = itertools.count(1)
        self.owner = dict(st_uid=os.getuid(), st_gid=os.getgid())

    def _document_bytes(self, path):
        name = path.removeprefix("/")
        if name.startswith("@sha256-"):
            # Long IDs cannot be recovered from their digest.
            document_id = next((key for key in self.store.list_documents()
                                if filename(key) == name), None)
        elif name.startswith("@id-"):
            document_id = unquote(name.removeprefix("@id-"))
        else:
            document_id = name
        if document_id and filename(document_id) == name:
            try:
                return self.store.render(document_id, plain=not self.connected).encode("utf-8")
            except KeyError:
                pass
        raise FuseOSError(errno.ENOENT)

    def _opened_bytes(self, info):
        try:
            return self.handles[info.fh]
        except KeyError as error:
            raise FuseOSError(errno.EBADF) from error

    def getattr(self, path, info=None):
        if path == "/":
            return dict(st_mode=stat.S_IFDIR | 0o555, st_nlink=2, **self.owner)
        if info:
            size = len(self._opened_bytes(info))
        else:
            size = len(self._document_bytes(path))
        return dict(st_mode=stat.S_IFREG | 0o444, st_nlink=1, st_size=size, **self.owner)

    def readdir(self, path, handle):
        if path != "/":
            self._document_bytes(path)
            raise FuseOSError(errno.ENOTDIR)
        return [".", "..", *sorted(map(filename, self.store.list_documents()))]

    def open(self, path, info):
        if path == "/":
            raise FuseOSError(errno.EISDIR)
        if info.flags & (os.O_ACCMODE | os.O_TRUNC):
            raise FuseOSError(errno.EROFS)

        snapshot = self._document_bytes(path)
        info.fh = next(self.next_handle)
        # Do not let a page cached from one open leak into another open.
        info.direct_io = True
        self.handles[info.fh] = snapshot
        return 0

    def read(self, path, size, offset, info):
        return self._opened_bytes(info)[offset : offset + size]

    def release(self, path, info):
        self.handles.pop(info.fh, None)
        return 0


def main(store_factory=Store):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path, help="existing portable store")
    parser.add_argument("mountpoint", type=Path, help="empty mount directory")
    parser.add_argument("--connected", action="store_true", help="include portable snapshot envelopes")
    args = parser.parse_args()
    if not args.store.exists():
        parser.error("the store must already exist")
    if not args.mountpoint.is_dir() or any(args.mountpoint.iterdir()):
        parser.error("the mountpoint must be an empty directory")

    FUSE(
        Documents(store_factory(args.store), connected=args.connected),
        str(args.mountpoint),
        raw_fi=True,
        foreground=True,
        nothreads=True,
        ro=True,
        default_permissions=True,
        attr_timeout=0,
        entry_timeout=0,
        negative_timeout=0,
        fsname="global-blocks",
        subtype="global-blocks",
    )


if __name__ == "__main__":
    main()
