"""Exploratory read-only FUSE server with one reusable SQLite reader and last result."""
from pathlib import Path
import sqlite3

from portable.engine import Store

CACHE_LIMIT = 256 * 1024


class ReusedReader(Store):
    """For this experiment, FUSE serializes requests in one foreground thread."""

    def __init__(self, path):
        super().__init__(path)
        self.reader = None
        self.identity = None
        self.cached = None

    def render(self, document_id, *, plain=False):
        inode = self.path.stat()
        identity = (inode.st_dev, inode.st_ino)
        if self.identity != identity:
            if self.reader is not None:
                self.reader.close()
            self.reader = sqlite3.connect(Path(self.path).as_uri() + "?mode=ro",
                                          uri=True, isolation_level=None)
            self.identity = identity
            self.cached = None
        db = self.reader
        db.execute("BEGIN")
        try:
            epoch, = db.execute("PRAGMA data_version").fetchone()
            key = (epoch, document_id, plain)
            if self.cached and self.cached[0] == key:
                return self.cached[1]
            _, parts = self._document(db, document_id)
            text = self._render(db, document_id, parts, plain=plain)
            self.cached = (key, text) if len(text.encode("utf-8")) <= CACHE_LIMIT else None
            return text
        finally:
            db.rollback()  # Release this read snapshot before the next filesystem call.


if __name__ == "__main__":
    from portable.linux.mount import main
    main(store_factory=ReusedReader)
