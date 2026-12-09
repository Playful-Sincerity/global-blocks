"""Opt-in, local, connected editing mount. Run against a disposable store."""
import argparse
from dataclasses import dataclass
import errno
import hashlib
import os
from pathlib import Path
import re
import stat
from tempfile import mkstemp

from portable.engine import Conflict, Store
from portable.linux.mount import Documents, FUSE, FuseOSError, filename


HEADER = re.compile(rb"<!-- gb-edit (view-[0-9a-f]{64}) -->\n")


@dataclass
class OpenFile:
    body: bytes | None = None
    fd: int | None = None
    stage: Path | None = None
    document: str | None = None
    dirty: bool = False


class EditingDocuments(Documents):
    def __init__(self, store, recovery):
        super().__init__(store, connected=True)
        self.recovery = recovery
        self.documents = {"/" + filename(key): key for key in store.list_documents()}
        self.temporary = {}

    def _bytes(self, document):
        view = self.store.preview_edit(document)
        return f"<!-- gb-edit {view.token} -->\n".encode() + view.text.encode()

    def _staging(self):
        fd, name = mkstemp(prefix="pending-", suffix=".md", dir=self.recovery)
        return fd, Path(name)

    def _handle(self, info, opened):
        info.direct_io = True
        info.fh = next(self.next_handle)
        self.handles[info.fh] = opened
        return 0

    def getattr(self, path, info=None):
        if path == "/":
            return dict(st_mode=stat.S_IFDIR | 0o700, st_nlink=2, **self.owner)
        if info and info.fh in self.handles:
            opened = self.handles[info.fh]
            size = len(opened.body) if opened.fd is None else os.fstat(opened.fd).st_size
        elif path in self.temporary:
            size = self.temporary[path].stat().st_size
        elif path in self.documents:
            size = len(self._bytes(self.documents[path]))
        else:
            raise FuseOSError(errno.ENOENT)
        return dict(st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_size=size, **self.owner)

    def readdir(self, path, handle):
        if path != "/":
            raise FuseOSError(errno.ENOTDIR)
        return [".", "..", *(p[1:] for p in sorted(self.documents.keys() | self.temporary.keys()))]

    def open(self, path, info):
        if path in self.temporary:
            fd = os.open(self.temporary[path], info.flags & (os.O_ACCMODE | os.O_TRUNC))
            return self._handle(info, OpenFile(fd=fd, stage=self.temporary[path]))
        if path not in self.documents:
            raise FuseOSError(errno.ENOENT)
        document = self.documents[path]
        body = self._bytes(document)
        if info.flags & os.O_ACCMODE == os.O_RDONLY:
            return self._handle(info, OpenFile(body=body))
        fd, stage = self._staging()
        truncated = bool(info.flags & os.O_TRUNC)
        if not truncated:
            with open(fd, "wb", closefd=False) as stream:
                stream.write(body)
        return self._handle(info, OpenFile(fd=fd, stage=stage, document=document, dirty=truncated))

    def create(self, path, mode, info):
        if path in self.documents or path in self.temporary:
            raise FuseOSError(errno.EEXIST)
        fd, stage = self._staging()
        self.temporary[path] = stage
        return self._handle(info, OpenFile(fd=fd, stage=stage))

    def read(self, path, size, offset, info):
        opened = self.handles[info.fh]
        if opened.fd is None:
            return opened.body[offset:offset + size]
        return os.pread(opened.fd, size, offset)

    def write(self, path, data, offset, info):
        opened = self.handles[info.fh]
        if opened.fd is None:
            raise FuseOSError(errno.EBADF)
        written = os.pwrite(opened.fd, data, offset)
        opened.dirty = True
        return written

    def truncate(self, path, length, info=None):
        if info:
            opened = self.handles[info.fh]
            if opened.fd is None:
                raise FuseOSError(errno.EBADF)
            os.ftruncate(opened.fd, length)
            opened.dirty = True
        elif path in self.temporary:
            os.truncate(self.temporary[path], length)
        else:
            raise FuseOSError(errno.EOPNOTSUPP)
        return 0

    def _publish(self, document, stage):
        # Keep the complete submitted bytes before any editor cleanup can unlink its temp.
        with stage.open("rb") as stream:
            os.fsync(stream.fileno())
            data = stream.read()
        match = HEADER.match(data)
        try:
            if not match:
                raise Conflict("Missing editing base header")
            self.store.publish_edit(document, match[1].decode("ascii"), data[match.end():].decode("utf-8"))
        except (Conflict, UnicodeError) as error:
            identity = hashlib.sha256(document.encode() + b"\0" + data).hexdigest()
            retained = self.recovery / f"conflict-{identity}.md"
            fd, draft = self._staging()
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(draft, retained)
                except FileExistsError:
                    if retained.read_bytes() != data:
                        raise FuseOSError(errno.EIO)
            finally:
                draft.unlink(missing_ok=True)
            print(f"{document}: {error}. Proposal retained at {retained}", flush=True)
            raise FuseOSError(errno.ESTALE) from error

    def flush(self, path, info):
        opened = self.handles[info.fh]
        if opened.document and opened.dirty:
            self._publish(opened.document, opened.stage)
            opened.dirty = False
        return 0

    def fsync(self, path, datasync, info):
        opened = self.handles[info.fh]
        if opened.fd is not None:
            os.fsync(opened.fd)
        return self.flush(path, info)

    def release(self, path, info):
        opened = self.handles.pop(info.fh)
        if opened.fd is not None:
            os.close(opened.fd)
        if opened.document and not opened.dirty:
            opened.stage.unlink(missing_ok=True)
        return 0

    def rename(self, old, new):
        if old not in self.temporary or new not in self.documents:
            raise FuseOSError(errno.EOPNOTSUPP)
        stage = self.temporary[old]
        # Publishing an open replacement could strand subsequent writes on its old inode.
        if any(handle.stage == stage for handle in self.handles.values()):
            raise FuseOSError(errno.EBUSY)
        self._publish(self.documents[new], stage)
        del self.temporary[old]
        stage.unlink()
        return 0

    def chmod(self, path, mode):
        # The editing projection has a fixed private mode. Editors may reapply it.
        current = self.getattr(path)["st_mode"]
        if stat.S_IMODE(current) != stat.S_IMODE(mode):
            raise FuseOSError(errno.EPERM)
        return 0

    def chown(self, path, uid, gid):
        self.getattr(path)
        if uid not in (-1, os.getuid()) or gid not in (-1, os.getgid()):
            raise FuseOSError(errno.EPERM)
        return 0

    def unlink(self, path):
        if path not in self.temporary:
            raise FuseOSError(errno.EPERM)
        self.temporary.pop(path).unlink()
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("mountpoint", type=Path)
    parser.add_argument("recovery", type=Path, help="existing private directory outside the mount")
    args = parser.parse_args()
    recovery = args.recovery.resolve()
    mount = args.mountpoint.resolve()
    if (not args.store.is_file() or not mount.is_dir() or any(mount.iterdir())
            or not recovery.is_dir() or recovery.is_relative_to(mount)
            or recovery.stat().st_uid != os.getuid() or recovery.stat().st_mode & 0o077):
        parser.error("Use an existing store, an empty mountpoint and an owner-only recovery directory")
    FUSE(EditingDocuments(Store(args.store), recovery), str(mount), foreground=True,
         nothreads=True, raw_fi=True, atomic_o_trunc=True, default_permissions=True,
         attr_timeout=0, entry_timeout=0, negative_timeout=0, fsname="global-blocks-edit")


if __name__ == "__main__":
    main()
