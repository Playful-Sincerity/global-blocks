"""Durable revision observations and acknowledged corrections for active sessions."""
from dataclasses import dataclass
import json
import re
from uuid import uuid4

from portable.engine import Store, snapshot


READ_HEADER = "GB-READ/1 "
READ_END = "\nGB-END/1 "
MAX_READ_BYTES = 32_768
MAX_BODY_BYTES = 1_500
BATCH_SIZE = 4
TOKEN = re.compile("[0-9a-f]{32}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS active_observations (
    session TEXT NOT NULL,
    block_id TEXT NOT NULL REFERENCES blocks(id),
    revision INTEGER NOT NULL,
    document TEXT NOT NULL,
    offered_revision INTEGER,
    offer_token TEXT UNIQUE,
    PRIMARY KEY (session, block_id)
)
"""


READ_EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS active_read_events (
    session TEXT NOT NULL,
    event_id TEXT NOT NULL,
    PRIMARY KEY (session, event_id)
)
"""

STALE_READS_SCHEMA = """
CREATE TABLE IF NOT EXISTS active_stale_reads (
    session TEXT NOT NULL,
    block_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    document TEXT NOT NULL,
    PRIMARY KEY (session, block_id),
    FOREIGN KEY (session, block_id) REFERENCES active_observations(session, block_id)
)
"""


@dataclass(frozen=True)
class Correction:
    block_id: str
    previous_revision: int
    revision: int
    document: str
    body: str | None
    token: str | None
    stale_read_revision: int | None = None


def read_frame(store: Store, document: str) -> str:
    """Render an opt-in whole connected read, with a truncation-detecting frame."""
    text = store.render(document)
    metadata = json.dumps(document, ensure_ascii=True)
    checksum = snapshot.digest(metadata + "\n" + text)
    frame = READ_HEADER + metadata + "\n" + text + READ_END + checksum + "\n"
    if len(frame.encode("utf-8")) > MAX_READ_BYTES:
        raise ValueError("Connected read exceeds active delivery's framing limit")
    return frame


def _decode_frame(frame: str) -> tuple[str, str]:
    if not isinstance(frame, str) or not frame.startswith(READ_HEADER) or len(frame) > MAX_READ_BYTES:
        raise ValueError("Expected a complete connected read")
    if len(frame.encode("utf-8")) > MAX_READ_BYTES:
        raise ValueError("Connected read exceeds framing limit")
    metadata, newline, payload = frame[len(READ_HEADER):].partition("\n")
    text, closer, checksum = payload.rpartition(READ_END)
    if not newline or not closer or checksum != snapshot.digest(metadata + "\n" + text) + "\n":
        raise ValueError("Incomplete or changed read payload")
    document = json.loads(metadata)
    _identity(document)
    return document, text


def _identity(value: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError("Expected a nonempty identity")


class ActiveDelivery:
    """Opt-in registry in the Store database, indexed by session and block."""

    def __init__(self, store: Store):
        self.store = store
        # A fresh hook process usually opens an already initialized database.
        with store._transaction(write=False) as db:
            ready, = db.execute("""
                SELECT count(*) FROM sqlite_schema WHERE type='table' AND name IN
                  ('active_observations', 'active_read_events', 'active_stale_reads')
                """).fetchone()
        if ready == 3:
            return
        with store._transaction() as db:
            db.execute(SCHEMA)
            db.execute(READ_EVENTS_SCHEMA)
            db.execute(STALE_READS_SCHEMA)

    def observe(
        self, session: str, delivered_frame: str, *, document: str | None = None,
        event_id: str | None = None,
    ) -> int:
        """Record only complete, authenticated-by-caller tool output. Return advances."""
        _identity(session)
        source, text = _decode_frame(delivered_frame)
        if document is not None and source != document:
            raise ValueError("Read frame is for a different document")
        return self._observe(session, source, text, event_id=event_id, verify_document=False)

    def observe_document(
        self, session: str, document: str, delivered_text: str, *, event_id: str | None = None,
    ) -> int:
        """Accept raw connected text only if the entire mapped document matches."""
        _identity(session)
        _identity(document)
        if not isinstance(delivered_text, str) or len(delivered_text) > MAX_READ_BYTES:
            raise ValueError("Expected a bounded complete document")
        if len(delivered_text.encode("utf-8")) > MAX_READ_BYTES:
            raise ValueError("Document exceeds active delivery's read limit")
        return self._observe(session, document, delivered_text, event_id=event_id, verify_document=True)

    def _observe(
        self, session: str, document: str, text: str, *, event_id: str | None, verify_document: bool,
    ) -> int:
        if event_id is not None:
            _identity(event_id)
        live = {}
        for occurrence in snapshot.decode(text):
            meta = occurrence.metadata
            if meta["mode"] != "live":
                continue
            if meta["origin"] != document:
                raise ValueError("Occurrence belongs to a different document")
            block_id, revision = meta["id"], meta["version"]
            if snapshot.digest(occurrence.body) != meta["hash"]:
                raise ValueError("Connected read body differs from its occurrence metadata")
            if block_id in live and live[block_id] != (revision, occurrence.body):
                raise ValueError("Live occurrences disagree about the read revision")
            live[block_id] = (revision, occurrence.body)
        if not live:
            return 0
        with self.store._transaction() as db:
            if verify_document:
                _, parts = self.store._document(db, document)
                revisions = {block: values[0] for block, values in live.items()}
                expected = self.store._render(db, document, parts, live_revisions=revisions)
                if expected != text:
                    raise ValueError("Partial read or mismatch against the mapped connected document")
            if event_id is not None:
                inserted = db.execute("""
                    INSERT INTO active_read_events VALUES (?, ?)
                    ON CONFLICT(session, event_id) DO NOTHING
                    """, (session, event_id)).rowcount
                if not inserted:
                    return 0
            changed = 0
            for block_id, (revision, body) in live.items():
                if not verify_document and self.store._block(db, block_id, revision)[1] != body:
                    raise ValueError("Connected read differs from stored revision")
                advanced = db.execute("""
                    INSERT INTO active_observations (session, block_id, revision, document)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(session, block_id) DO UPDATE SET
                        revision=excluded.revision, document=excluded.document,
                        offered_revision=NULL, offer_token=NULL
                    WHERE excluded.revision > active_observations.revision
                    """, (session, block_id, revision, document)).rowcount
                changed += advanced
                if advanced or event_id is not None:
                    self._record_stale_read(db, session, block_id, revision, document, advanced)
            return changed

    @staticmethod
    def _record_stale_read(db, session, block_id, revision, document, advanced):
        key = (session, block_id)
        if advanced:
            db.execute("DELETE FROM active_stale_reads WHERE session=? AND block_id=?", key)
            return  # The monotone upsert already invalidated any offer.
        receipt, = db.execute("""
            SELECT revision FROM active_observations WHERE session=? AND block_id=?
            """, key).fetchone()
        if revision < receipt:
            db.execute("""
                INSERT INTO active_stale_reads VALUES (?, ?, ?, ?)
                ON CONFLICT(session, block_id) DO UPDATE SET
                    revision=excluded.revision, document=excluded.document
                """, (*key, revision, document))
        else:
            cleared = db.execute(
                "DELETE FROM active_stale_reads WHERE session=? AND block_id=?", key
            ).rowcount
            if not cleared:
                return
        # A prior token cannot acknowledge bytes that entered context after its offer.
        db.execute("""
            UPDATE active_observations SET offered_revision=NULL, offer_token=NULL
            WHERE session=? AND block_id=?
            """, key)

    def pending(self, session: str, *, after_block: str | None = None) -> list[Correction]:
        """Offer bounded current-head corrections until confirmed or read anew."""
        _identity(session)
        if after_block is not None and not snapshot.ID.fullmatch(after_block):
            raise ValueError("Expected a block ID for the page cursor")
        # Either a new head or a freshly reintroduced old live read needs an offer.
        # No watermark moves here: an update racing a quiet check remains eligible.
        with self.store._transaction(write=False) as db:
            ready = db.execute("""
                SELECT 1 FROM active_stale_reads WHERE session=?
                UNION ALL
                SELECT 1 FROM active_observations o JOIN blocks b ON b.id=o.block_id
                WHERE o.session=? AND b.head > o.revision LIMIT 1
                """, (session, session)).fetchone()
        if ready is None:
            return []
        # Recheck inside the write transaction before issuing or reusing a token.
        with self.store._transaction() as db:
            rows = db.execute("""
                SELECT o.block_id, o.revision, b.head, COALESCE(s.document, o.document),
                       o.offered_revision, o.offer_token, s.revision,
                       CASE WHEN length(CAST(r.body AS BLOB)) <= ? THEN r.body END
                FROM active_observations o
                LEFT JOIN active_stale_reads s ON s.session=o.session AND s.block_id=o.block_id
                JOIN blocks b ON b.id=o.block_id
                JOIN block_revisions r ON r.block_id=b.id AND r.revision=b.head
                WHERE o.session=? AND (b.head > o.revision OR s.revision IS NOT NULL)
                ORDER BY CASE
                    WHEN ? IS NULL THEN (length(CAST(r.body AS BLOB)) > ?)
                    ELSE (o.block_id <= ?)
                END, o.block_id
                LIMIT ?
                """, (MAX_BODY_BYTES, session, after_block, MAX_BODY_BYTES, after_block, BATCH_SIZE)).fetchall()
            corrections = []
            for block_id, seen, head, document, offered, token, stale, body in rows:
                if body is None:
                    token = None
                elif offered != head:
                    token = uuid4().hex
                    db.execute("""
                        UPDATE active_observations SET offered_revision=?, offer_token=?
                        WHERE session=? AND block_id=?
                        """, (head, token, session, block_id))
                corrections.append(Correction(block_id, seen, head, document, body, token, stale))
            return corrections

    def acknowledge(self, session: str, corrections: list[str]) -> int:
        """Advance for current offers from this session. Repeated acknowledgments are safe."""
        _identity(session)
        if len(corrections) > BATCH_SIZE or any(not TOKEN.fullmatch(token) for token in corrections):
            raise ValueError("Expected the opaque tokens from one correction batch")
        with self.store._transaction() as db:
            applied = 0
            for token in corrections:
                offer = db.execute("SELECT block_id FROM active_observations WHERE session=? AND offer_token=?",
                                   (session, token)).fetchone()
                if offer is None:
                    continue
                key = (session, offer[0])
                db.execute("""
                    UPDATE active_observations
                    SET revision=MAX(revision, offered_revision), offered_revision=NULL, offer_token=NULL
                    WHERE session=? AND block_id=?
                    """, key)
                db.execute("DELETE FROM active_stale_reads WHERE session=? AND block_id=?", key)
                applied += 1
            return applied
