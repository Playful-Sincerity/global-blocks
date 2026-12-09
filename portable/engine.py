"""SQLite-backed trial for editing connected Global Blocks snapshots."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from portable.attach import attach_new


snapshot = import_module("plugins.global-blocks.filesystem.snapshot")
Conflict = snapshot.Conflict


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Ref:
    block_id: str
    revision: int | None = None


@dataclass(frozen=True)
class View:
    token: str
    text: str
    revision: int


@dataclass(frozen=True)
class SaveResult:
    document_id: str
    revision: int
    updated_block: tuple[str, int] | None


SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks (
    id TEXT PRIMARY KEY,
    head INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS block_revisions (
    block_id TEXT NOT NULL REFERENCES blocks(id),
    revision INTEGER NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (block_id, revision)
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    parts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS edit_bases (
    token TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    revision INTEGER NOT NULL,
    rendered TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS saves (
    request_id TEXT PRIMARY KEY,
    token TEXT NOT NULL REFERENCES edit_bases(token),
    edited_hash TEXT NOT NULL,
    revision INTEGER NOT NULL,
    block_id TEXT,
    block_revision INTEGER
);
"""


def _encode_parts(
    parts: Iterable[Text | Ref], occurrence_ids: Iterator[str] | None = None
) -> str:
    rows = []
    for part in parts:
        if isinstance(part, Text):
            if not isinstance(part.text, str):
                raise TypeError("Text requires a string")
            if not part.text:
                continue
            if rows and rows[-1][0] == "text":
                rows[-1][1] += part.text
            else:
                rows.append(["text", part.text])
        elif isinstance(part, Ref):
            if not isinstance(part.block_id, str) or not snapshot.ID.fullmatch(part.block_id):
                raise ValueError("Invalid block identity")
            if part.revision is not None and (type(part.revision) is not int or part.revision < 1):
                raise ValueError("Invalid pinned revision")
            occurrence_id = uuid4().hex if occurrence_ids is None else next(occurrence_ids)
            rows.append(["ref", part.block_id, part.revision, occurrence_id])
        else:
            raise TypeError("Document parts must be Text or Ref")
    return json.dumps(rows, ensure_ascii=False)


def _parts_from_snapshot(edited: str, occurrences: list) -> Iterator[Text | Ref]:
    offset = 0
    for occurrence in occurrences:
        meta = occurrence.metadata
        revision = meta["version"] if meta["mode"] == "pinned" else None
        yield Text(edited[offset:occurrence.start])
        yield Ref(meta["id"], revision)
        offset = occurrence.end
    yield Text(edited[offset:])


def _encode_occurrence(
    body: str, block_id: str, revision: int, document_id: str, mode: str, occurrence_id: str
) -> str:
    # The legacy encoder owns the wire format but chooses a fresh token each call.
    # Replace its header and closer tokens, leaving the body bytes alone.
    encoded = snapshot.encode(body, block_id, revision, document_id, mode)
    header, separator, body_and_closer = encoded.partition(" -->\n")
    body_text, closer, old_token = body_and_closer.rpartition("\n" + snapshot.END)
    old_token = old_token.removesuffix(" -->")
    token = occurrence_id
    nonce = 0
    while "\n" + snapshot.END + token + " -->" in body:
        nonce += 1
        token = snapshot.digest(f"{occurrence_id}:{nonce}")[:32]
    header = header.replace(f'"token": "{old_token}"', f'"token": "{token}"')
    return header + separator + body_text + closer + token + " -->"


class Store:
    """Open a file-backed trial database. Each call owns a SQLite transaction."""

    def __init__(self, path: str | Path, *, initialize: bool = True):
        if str(path) == ":memory:":
            raise ValueError("Use a file so transactions share the same database")
        self.path = Path(path).resolve()
        if not initialize:
            if not self.path.is_file():
                raise FileNotFoundError(self.path)
            return
        with self._transaction() as db:
            for statement in SCHEMA.strip().split(";"):
                if statement.strip():
                    db.execute(statement)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def _transaction(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def create_block(self, block_id: str, text: str) -> int:
        if not isinstance(block_id, str) or not snapshot.ID.fullmatch(block_id):
            raise ValueError("Invalid block identity")
        if not isinstance(text, str):
            raise TypeError("Block text must be a string")
        with self._transaction() as db:
            db.execute("INSERT INTO blocks VALUES (?, 1)", (block_id,))
            db.execute("INSERT INTO block_revisions VALUES (?, 1, ?)", (block_id, text))
        return 1

    def create_document(self, document_id: str, parts: Iterable[Text | Ref]) -> int:
        if not isinstance(document_id, str) or not document_id:
            raise ValueError("Document identity must be a nonempty string")
        encoded = _encode_parts(parts)
        with self._transaction() as db:
            rendered = self._render(db, document_id, encoded)
            expected = sum(row[0] == "ref" for row in json.loads(encoded))
            if len(snapshot.decode(rendered)) != expected:
                raise Conflict("Connected envelopes in prose require explicit references")
            snapshot.plan_save(rendered, rendered)
            db.execute("INSERT INTO documents VALUES (?, 1, ?)", (document_id, encoded))
        return 1

    def list_documents(self) -> list[str]:
        with self._transaction(write=False) as db:
            return [row[0] for row in db.execute("SELECT id FROM documents ORDER BY id")]

    @staticmethod
    def _document(db: sqlite3.Connection, document_id: str) -> tuple[int, str]:
        row = db.execute(
            "SELECT revision, parts FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(document_id)
        return row

    @staticmethod
    def _block(db: sqlite3.Connection, block_id: str, revision: int | None) -> tuple[int, str]:
        row = db.execute(
            """
            SELECT r.revision, r.body
            FROM blocks b JOIN block_revisions r ON r.block_id = b.id
            WHERE b.id = ? AND r.revision = COALESCE(?, b.head)
            """,
            (block_id, revision),
        ).fetchone()
        if row is None:
            raise KeyError((block_id, revision))
        return row

    def read_block(self, block_id: str, revision: int | None = None) -> tuple[int, str]:
        with self._transaction(write=False) as db:
            return self._block(db, block_id, revision)

    def _render(
        self, db: sqlite3.Connection, document_id: str, parts: str, *, plain: bool = False,
        live_revisions: dict[str, int] | None = None,
    ) -> str:
        pieces = []
        for kind, value, *options in json.loads(parts):
            if kind == "text":
                pieces.append(value)
                continue
            pinned, occurrence_id = options
            version = live_revisions.get(value) if pinned is None and live_revisions else pinned
            revision, body = self._block(db, value, version)
            mode = "live" if pinned is None else "pinned"
            pieces.append(body if plain else _encode_occurrence(
                body, value, revision, document_id, mode, occurrence_id
            ))
        return "".join(pieces)

    def render(self, document_id: str, *, plain: bool = False) -> str:
        """Read a consistent view without persisting a save token."""
        with self._transaction(write=False) as db:
            _, parts = self._document(db, document_id)
            return self._render(db, document_id, parts, plain=plain)

    def _edit_view(self, db: sqlite3.Connection, document_id: str) -> View:
        revision, parts = self._document(db, document_id)
        text = self._render(db, document_id, parts)
        identity = json.dumps([document_id, revision, snapshot.digest(text)], ensure_ascii=True)
        return View("view-" + snapshot.digest(identity), text, revision)

    def preview_edit(self, document_id: str) -> View:
        """Describe one editing base without changing storage on ordinary reads."""
        with self._transaction(write=False) as db:
            return self._edit_view(db, document_id)

    def publish_edit(self, document_id: str, token: str, text: str) -> SaveResult:
        """Bind an editor's preserved header to a trusted view, then apply the normal save."""
        with self._transaction() as db:
            prior = db.execute("SELECT document_id FROM edit_bases WHERE token = ?", (token,)).fetchone()
            if prior is None:
                view = self._edit_view(db, document_id)
                if token != view.token:
                    raise Conflict("Editing base has changed or cannot be verified")
                db.execute("INSERT INTO edit_bases VALUES (?, ?, ?, ?)",
                           (token, document_id, view.revision, view.text))
            elif prior != (document_id,) or not token.startswith("view-"):
                raise Conflict("Editing base belongs to a different document")
        # The standard save rechecks the trusted base under its own write lock.
        return self.save(token, text, "mounted:" + token + ":" + snapshot.digest(text))

    def open(self, document_id: str) -> View:
        """Capture the trusted view and persist its token for conditional save."""
        with self._transaction() as db:
            revision, parts = self._document(db, document_id)
            rendered = self._render(db, document_id, parts)
            token = uuid4().hex
            db.execute("INSERT INTO edit_bases VALUES (?, ?, ?, ?)",
                       (token, document_id, revision, rendered))
            return View(token, rendered, revision)

    def save(self, token: str, edited_text: str, request_id: str) -> SaveResult:
        """Commit a conditional edit or replay the receipt for the same request."""
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("Request identity must be a nonempty string")
        edited_hash = snapshot.digest(edited_text)
        with self._transaction() as db:
            base = db.execute(
                "SELECT document_id, revision, rendered FROM edit_bases WHERE token = ?",
                (token,),
            ).fetchone()
            if base is None:
                raise Conflict("Unknown edit token")
            document_id, base_revision, rendered = base
            prior = db.execute(
                """
                SELECT token, edited_hash, revision, block_id, block_revision
                FROM saves WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()
            if prior is not None:
                saved_token, saved_hash, revision, block_id, block_revision = prior
                if (saved_token, saved_hash) != (token, edited_hash):
                    raise Conflict("Request identity already belongs to a different save")
                updated = (block_id, block_revision) if block_id is not None else None
                return SaveResult(document_id, revision, updated)

            current_revision, current_parts = self._document(db, document_id)
            if current_revision != base_revision:
                raise Conflict("Document changed since it was opened")

            plan = snapshot.plan_save(rendered, edited_text)
            updates = plan["updates"]
            if len(updates) > 1:
                raise Conflict("One save can update at most one shared block")
            occurrences = snapshot.decode(edited_text)
            updated = None
            if updates:
                update = updates[0]
                block_id = update["block_id"]
                revision, text = self._block(db, block_id, None)
                if revision != update["expected_version"] or snapshot.digest(text) != update["expected_hash"]:
                    raise Conflict("Shared block changed since it was opened: " + block_id)
                block_revision = revision + 1
                db.execute("INSERT INTO block_revisions VALUES (?, ?, ?)",
                           (block_id, block_revision, update["content"]))
                db.execute("UPDATE blocks SET head = ? WHERE id = ?", (block_revision, block_id))
                updated = (block_id, block_revision)

            # The document revision matched, so the trusted base's occurrence
            # order still corresponds to the stored reference order.
            stored_ids = (row[3] for row in json.loads(current_parts) if row[0] == "ref")
            base_ids = {
                block.metadata["token"]: occurrence_id
                for block, occurrence_id in zip(snapshot.decode(rendered), stored_ids, strict=True)
            }
            edited_ids = (base_ids[block.metadata["token"]] for block in occurrences)
            new_parts = _encode_parts(_parts_from_snapshot(edited_text, occurrences), edited_ids)
            new_parts = attach_new(db, current_parts, new_parts)
            revision = current_revision
            if new_parts != current_parts:
                revision += 1
                db.execute("UPDATE documents SET revision = ?, parts = ? WHERE id = ?",
                           (revision, new_parts, document_id))
            db.execute("INSERT INTO saves VALUES (?, ?, ?, ?, ?, ?)",
                       (request_id, token, edited_hash, revision, *(updated or (None, None))))
            return SaveResult(document_id, revision, updated)
