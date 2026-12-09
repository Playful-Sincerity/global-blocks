"""Warm local API timings for the active delivery mechanism, excluding fixture setup."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from portable.active_delivery import ActiveDelivery, read_frame
from portable.engine import Ref, Store, Text, snapshot


REPEATS = 12


def measure(operation):
    started = perf_counter_ns()
    result = operation()
    return result, (perf_counter_ns() - started) / 1000


def run(tracked, sessions, unrelated):
    with TemporaryDirectory(prefix="gb-active-scale-") as tmp:
        database = Path(tmp) / "scale.sqlite"
        store = Store(database)
        delivery = ActiveDelivery(store)
        blocks = [f"blk_{index + 1:026X}" for index in range(tracked + unrelated)]
        for index, block in enumerate(blocks):
            store.create_block(block, f"Synthetic source {index} at initial revision.")
        parts = [part for block in blocks[:tracked] for part in (Ref(block), Text("\n"))]
        store.create_document("live", parts)
        store.create_document("publisher", [Ref(blocks[0])])
        frame = read_frame(store, "live")
        for index in range(sessions):
            assert delivery.observe(f"session-{index}", frame) == tracked
        reader = "session-0"

        timings = {op: [] for op in ("observe_full", "quiet", "first_offer", "retry", "ack")}
        for index in range(REPEATS):
            seen, duration = measure(lambda: delivery.observe(f"new-reader-{index}", frame))
            assert seen == tracked
            timings["observe_full"].append(duration)
            quiet, duration = measure(lambda: delivery.pending(reader))
            assert quiet == []
            timings["quiet"].append(duration)

            view = store.open("publisher")
            occurrence, = snapshot.decode(view.text)
            start = view.text.index(" -->\n") + len(" -->\n")
            body = f"Synthetic source changed for trial {index}."
            edited = view.text[:start] + body + view.text[start + len(occurrence.body):]
            save = store.save(view.token, edited, f"publish-{index}")
            assert save.updated_block == (blocks[0], index + 2)

            offers, duration = measure(lambda: delivery.pending(reader))
            offer, = offers
            assert (offer.block_id, offer.previous_revision, offer.revision, offer.body) == (
                blocks[0], index + 1, index + 2, body)
            timings["first_offer"].append(duration)
            retry, duration = measure(lambda: delivery.pending(reader))
            assert retry == offers
            timings["retry"].append(duration)
            applied, duration = measure(lambda: delivery.acknowledge(reader, [offer.token]))
            assert applied == 1
            timings["ack"].append(duration)
        return {
            "tracked_blocks_per_session": tracked,
            "initial_sessions": sessions,
            "unrelated_blocks": unrelated,
            "full_read_bytes": len(frame.encode("utf-8")),
            "database_bytes_end": database.stat().st_size,
            "raw_microseconds": timings,
            "median_microseconds": {op: round(statistics.median(times), 1) for op, times in timings.items()},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    receipt = {
        "scope": "Single-process warm sequential calls with real SQLite transactions. "
                 "Fixture setup, source save, subprocess launch, hooks and model time excluded.",
        "system": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "sample_count_per_operation": REPEATS,
        "adapter_sha256": hashlib.sha256((ROOT / "portable/active_delivery.py").read_bytes()).hexdigest(),
        "workloads": [run(*size) for size in ((8, 1, 0), (8, 128, 2048), (64, 128, 2048))],
    }
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n")
    for row in receipt["workloads"]:
        print(row["tracked_blocks_per_session"], row["initial_sessions"], row["median_microseconds"])


if __name__ == "__main__":
    main()
