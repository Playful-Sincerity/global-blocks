"""Measure update fan-out and text overhead with python3 -B -m portable.measure."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import platform
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Callable

from .engine import Ref, Store, Text


SCALES = (1, 32, 256)
REPEATS = 7
BLOCK_ID = "blk_" + "A" * 26
OLD = ("Shared guidance for café staff. Confirm the café hours before publishing.\n" * 16
       + "Status: draft.")
NEW = OLD.removesuffix("draft.") + "ready."
PREFIX = "# Café notes\n\n"
SUFFIX = "\n\nEnd of local notes.\n"
TABLE_KEYS = {"blocks": 1, "block_revisions": 2, "documents": 1, "edit_bases": 1, "saves": 1}


def row_snapshot(path: Path) -> dict:
    """Read independently committed rows, keyed by the schema's primary keys."""
    with closing(sqlite3.connect(path)) as db:
        return {
            table: {row[:key_size]: row[key_size:] for row in db.execute(f"SELECT * FROM {table}")}
            for table, key_size in TABLE_KEYS.items()
        }


def changed_rows(before: dict, after: dict) -> dict:
    return {
        table: {
            "inserted": len(new.keys() - old.keys()),
            "updated": sum(old[key] != new[key] for key in old.keys() & new.keys()),
            "deleted": len(old.keys() - new.keys()),
        }
        for table, old in before.items()
        for new in (after[table],)
    }


def time_reads(source_read: Callable, all_reads: Callable) -> dict:
    workloads = {"source": source_read, "all_connected_documents": all_reads}
    observations = {label: [] for label in workloads}
    for read in workloads.values():
        read()  # Warmup stays outside the recorded samples.
    order = tuple(workloads)
    for repeat in range(REPEATS):
        for label in order if repeat % 2 == 0 else reversed(order):
            started = perf_counter_ns()
            workloads[label]()
            observations[label].append(perf_counter_ns() - started)
    return {
        label: {"median_ms": round(median(samples) / 1_000_000, 4), "samples_ns": samples}
        for label, samples in observations.items()
    }


def measure(root: Path, count: int) -> dict:
    root.mkdir()
    database = root / "store.sqlite"
    store = Store(database)
    store.create_block(BLOCK_ID, OLD)
    documents = [f"doc{index:03d}" for index in range(count)]
    for document in documents:
        store.create_document(document, [Text(PREFIX), Ref(BLOCK_ID), Text(SUFFIX)])
        (root / f"{document}.md").write_bytes(store.render(document).encode("utf-8"))

    source_view = store.open(documents[0])
    before = row_snapshot(database)
    save = store.save(source_view.token, source_view.text.replace(OLD, NEW, 1), "source-update")
    changes = changed_rows(before, row_snapshot(database))
    if save.updated_block != (BLOCK_ID, 2) or changes["documents"]["updated"]:
        raise RuntimeError(f"Unexpected source-update outcome: {save}, {changes}")

    def source_read() -> tuple[int, str]:
        return store.read_block(BLOCK_ID)

    def all_reads() -> list[str]:
        return [store.render(document) for document in documents]

    connected = all_reads()
    plain = [store.render(document, plain=True) for document in documents]
    if source_read() != (2, NEW) or any(text != PREFIX + NEW + SUFFIX for text in plain):
        raise RuntimeError("Source or plain document reopened at an unexpected revision")
    stale_copies = 0
    for document, text in zip(documents, connected, strict=True):
        copy = (root / f"{document}.md").read_bytes()
        if OLD.encode("utf-8") not in copy or NEW not in text or OLD in text:
            raise RuntimeError("Unexpected ordinary copy or connected document text")
        stale_copies += copy != text.encode("utf-8")

    plain_bytes = sum(len(text.encode("utf-8")) for text in plain)
    connected_bytes = sum(len(text.encode("utf-8")) for text in connected)
    return {
        "documents": count,
        "rows_changed_by_source_save": changes,
        "stale_ordinary_copies": stale_copies,
        "stale_connected_reopens": 0,
        "plain_utf8_bytes": plain_bytes,
        "connected_utf8_bytes": connected_bytes,
        "envelope_overhead_utf8_bytes": connected_bytes - plain_bytes,
        "repeated_body_utf8_bytes_in_either_rendering": count * len(NEW.encode("utf-8")),
        "warm_reopen_timing": time_reads(source_read, all_reads),
    }


def main() -> None:
    with TemporaryDirectory(prefix="gb-measure-") as directory:
        results = [measure(Path(directory) / str(count), count) for count in SCALES]
    print(json.dumps({
        "environment": {
            "system": platform.system(), "machine": platform.machine(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        },
        "source_body_utf8_bytes": len(NEW.encode("utf-8")),
        "source_body_sha256": sha256(NEW.encode("utf-8")).hexdigest(),
        "read_workloads": {
            "source": "one Store.read_block call",
            "all_connected_documents": "one Store.render call per document, each with its own transaction",
        },
        "timing_scope": "Local warm end-to-end engine reads. Excludes setup, verification, mount, and archive.",
        "byte_scope": "Rendered UTF-8 payloads. Excludes SQLite storage and filesystem allocation.",
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
