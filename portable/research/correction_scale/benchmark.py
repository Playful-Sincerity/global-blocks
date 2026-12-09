"""Run a paired, seeded correction-routing benchmark on a local SQLite store."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import sqlite3
import tempfile
from time import perf_counter_ns

from portable.engine import SCHEMA

try:
    import resource
except ImportError:
    resource = None

SCHEMA_EXTRA = """
CREATE TABLE dependency (
    id INTEGER PRIMARY KEY,
    session INTEGER NOT NULL,
    block_id TEXT NOT NULL REFERENCES blocks(id),
    seen INTEGER NOT NULL,
    pinned INTEGER NOT NULL
);
CREATE INDEX live_by_source_revision
    ON dependency (block_id, seen, session) WHERE pinned = 0;
CREATE TABLE generation (value INTEGER NOT NULL);
INSERT INTO generation VALUES (0);
CREATE TEMP TABLE changed (block_id TEXT PRIMARY KEY);
"""

# Both routes return the same revision tuples. Force traversal order so the
# SQLite planner cannot silently rewrite the full-scan control into the index.
SELECT = "SELECT d.session, d.block_id, d.seen, b.head FROM "
PREDICATE = " WHERE d.pinned = 0 AND d.seen < b.head ORDER BY d.session, d.block_id"
ROUTES = {
    "full_scan": (
        SELECT + "dependency d NOT INDEXED CROSS JOIN changed c ON c.block_id = d.block_id "
        "CROSS JOIN blocks b ON b.id = d.block_id" + PREDICATE
    ),
    "source_index": (
        SELECT + "changed c CROSS JOIN blocks b ON b.id = c.block_id "
        "CROSS JOIN dependency d INDEXED BY live_by_source_revision ON d.block_id = b.id"
        + PREDICATE
    ),
}
CASES = ("idle", "unrelated", "pins_only", "single", "hot", "burst", "churn")
MAX_ITEMS = 8
MAX_BYTES = 128
CHURN_RATE = 0.01


@dataclass(frozen=True)
class Fixture:
    sources: int
    sessions: int
    subscriptions: int
    fanout: int


def block_id(number):
    return f"s{number:07d}"


def compact_json(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def fixture_rows(config, seed):
    rng = random.Random(seed)
    used = set()
    rows = []

    def add(session, source, pinned):
        used.add((session, source))
        rows.append((len(rows), session, block_id(source), 1, pinned))

    # Sources 0 and 1 witness a change with no subscriptions and with pins only.
    for session in range(min(8, config.sessions)):
        add(session, 1, True)
    add(0, 2, False)
    for session in rng.sample(range(config.sessions), config.fanout):
        add(session, 3, False)
    for session in range(min(config.sessions, config.subscriptions - len(rows))):
        add(session, rng.randrange(4, config.sources), rng.random() < 0.2)
    while len(rows) < config.subscriptions:
        session = rng.randrange(config.sessions)
        source = rng.randrange(4, config.sources)
        if (session, source) not in used:
            add(session, source, rng.random() < 0.2)
    return rows


def open_fixture(path, config, rows):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA + SCHEMA_EXTRA)
    with db:
        db.executemany("INSERT INTO blocks VALUES (?, 1)",
                       ((block_id(i),) for i in range(config.sources)))
        db.execute("INSERT INTO block_revisions SELECT id, 1, 'synthetic revision' FROM blocks")
        db.executemany("INSERT INTO dependency VALUES (?, ?, ?, ?, ?)", rows)
    db.execute("ANALYZE")
    return db


class Workload:
    """Generate updates and expected revision tuples without querying SQLite."""

    def __init__(self, config, rows, seed):
        self.config = config
        self.rng = random.Random(seed ^ 0x5775)
        self.rows = list(rows)
        self.by_source = defaultdict(dict)
        self.used = set()
        for row in rows:
            row_id, session, source, seen, pinned = row
            self.by_source[source][row_id] = (session, seen, pinned)
            self.used.add((session, source))
        self.head = Counter()
        self.to_acknowledge = []

    def next(self, case):
        # A complete, simulated delivery records that this consumer has
        # incorporated the previous notice before the next synthetic event.
        for row_id, revision in self.to_acknowledge:
            _, session, source, _, pinned = self.rows[row_id]
            self.by_source[source][row_id] = (session, revision, pinned)
            self.rows[row_id] = (row_id, session, source, revision, pinned)
        self.to_acknowledge.clear()

        updates = []
        if case == "churn":
            for row_id in self.rng.sample(range(9 + self.config.fanout, len(self.rows)),
                                          max(1, int(len(self.rows) * CHURN_RATE))):
                _, session, old_source, _, _ = self.rows[row_id]
                new_source = block_id(self.rng.randrange(4, self.config.sources))
                while (session, new_source) in self.used:
                    new_source = block_id(self.rng.randrange(4, self.config.sources))
                self.used.remove((session, old_source))
                self.used.add((session, new_source))
                del self.by_source[old_source][row_id]
                seen, pinned = self.head[new_source] + 1, self.rng.random() < 0.2
                self.by_source[new_source][row_id] = (session, seen, pinned)
                self.rows[row_id] = (row_id, session, new_source, seen, pinned)
                updates.append((new_source, seen, pinned, row_id))

        fixed = {"idle": (), "unrelated": (0,), "pins_only": (1,),
                 "single": (2,), "hot": (3,)}
        indices = fixed.get(case)
        if indices is None:
            width = max(4, self.config.sources // 100) if case == "burst" else 16
            indices = (0, 1, 2, 3, *self.rng.sample(range(4, self.config.sources), width))
        sources = [block_id(i) for i in indices]
        expected = []
        for source in sources:
            self.head[source] += 1
            revision = self.head[source] + 1
            for row_id, (session, seen, pinned) in self.by_source[source].items():
                if not pinned:
                    expected.append((session, source, seen, revision))
                    self.to_acknowledge.append((row_id, revision))
        return sources, updates, sorted(expected)


def publish(db, sources, churn):
    # The temp change set is available to both routes. In a production API a
    # retained per-session cursor/journal would have to survive reconnects.
    with db:
        db.execute("DELETE FROM changed")
        if churn:
            db.executemany("UPDATE dependency SET block_id=?, seen=?, pinned=? WHERE id=?", churn)
        if sources:
            db.executemany("INSERT INTO changed VALUES (?)", ((source,) for source in sources))
            db.executemany("UPDATE blocks SET head = head + 1 WHERE id=?", ((s,) for s in sources))
            db.execute(
                "INSERT INTO block_revisions SELECT b.id, b.head, 'synthetic revision' "
                "FROM changed c JOIN blocks b ON b.id = c.block_id"
            )
            db.execute("UPDATE generation SET value = value + 1")


def check(db, arm, cursor):
    generation, = db.execute("SELECT value FROM generation").fetchone()
    if cursor == generation:
        return generation, []
    return generation, list(db.execute(ROUTES[arm]))


def drain(routed, retry):
    """Serialize and deliver to a simulated, idempotent per-session inbox."""
    queues = defaultdict(deque)
    for session, source, seen, revision in routed:
        queues[session].append((source, seen, revision))

    delivered = []
    seen_packets = set()
    marker = Counter()

    def accept(key):
        if key in seen_packets:
            return False
        seen_packets.add(key)
        delivered.append(key)
        return True
    for session, pending in queues.items():
        while pending:
            items = []
            size = 2  # JSON array brackets
            while pending and len(items) < MAX_ITEMS:
                encoded = compact_json(pending[0])
                next_size = size + len(encoded) + bool(items)
                if next_size > MAX_BYTES:
                    break
                items.append(encoded)
                pending.popleft()
                size = next_size
            if not items:
                raise ValueError("one correction exceeds the byte budget")
            packet = b"[" + b",".join(items) + b"]"
            marker["batches"] += 1
            marker["payload_bytes"] += len(packet)
            marker["max_batch_items"] = max(marker["max_batch_items"], len(items))
            marker["max_batch_bytes"] = max(marker["max_batch_bytes"], len(packet))
            key = (session, packet)
            if not accept(key):
                raise AssertionError("unexpected duplicate packet")
            # Replay the same bytes after a simulated lost acknowledgement.
            if retry:
                if accept(key):
                    raise AssertionError("retry delivered a duplicate packet")
                marker["replays_suppressed"] += 1
    return delivered, dict(marker)


def measure_arm(db, arm, cursor, sources, churn, retry):
    started = perf_counter_ns()
    if sources or churn:
        publish(db, sources, churn)
    discovery = perf_counter_ns()
    generation, routed = check(db, arm, cursor)
    delivery = perf_counter_ns()
    packets, delivery_counts = drain(routed, retry)
    serialized = perf_counter_ns()
    if routed:
        with db:
            db.executemany(
                "UPDATE dependency SET seen=? WHERE pinned=0 AND block_id=? AND seen=? AND session=?",
                ((revision, source, seen, session) for session, source, seen, revision in routed),
            )
    acknowledged = perf_counter_ns()
    return generation, routed, packets, {
        "publish_ns": discovery - started if sources or churn else 0,
        "discovery_ns": delivery - discovery,
        "delivery_ns": serialized - delivery,
        "ack_ns": acknowledged - serialized if routed else 0,
        "total_ns": acknowledged - started,
        **delivery_counts,
    }


def validate(expected, routed, packets):
    received = Counter((session, *item)
                       for session, packet in packets for item in json.loads(packet))
    wanted = Counter(expected)
    counts = {
        "missed_routes": sum((wanted - Counter(routed)).values()),
        "unexpected_routes": sum((Counter(routed) - wanted).values()),
        "drops": sum((wanted - received).values()),
        "unexpected_deliveries": sum((received - wanted).values()),
        "duplicates": sum(max(0, count - 1) for count in received.values()),
    }
    if any(counts.values()):
        raise AssertionError(counts)
    return counts


def high_water_rss_bytes():
    if resource is None:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Darwin":
        return peak
    if platform.system() == "Linux":
        return peak * 1024
    return None


def percentile(values, percent):
    ordered = sorted(values)
    return ordered[math.ceil(percent / 100 * len(ordered)) - 1]


def run(config, seed, samples, warmups, arm, root, out):
    rows = fixture_rows(config, seed)
    order = random.Random(seed ^ 0x90D4)
    workload = Workload(config, rows, seed)
    with closing(open_fixture(root / f"{arm}.sqlite", config, rows)) as db:
        plans = {
            route: [row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + sql)]
            for route, sql in ROUTES.items()
        }
        if (
            "SCAN d" not in " ".join(plans["full_scan"])
            or not any("SEARCH d" in plan and "live_by_source_revision" in plan
                       and "seen<" in plan for plan in plans["source_index"])
        ):
            raise AssertionError(plans)
        cursor = 0
        for trial in range(samples + warmups):
            cases = list(CASES)
            order.shuffle(cases)
            for case in cases:
                sources, churn, expected = workload.next(case)
                cursor, routed, packets, timing = measure_arm(
                    db, arm, cursor, sources, churn, retry=case == "churn"
                )
                counts = validate(expected, routed, packets)
                ungated_idle_ns = None
                if case == "idle":
                    # Clear a previous event's TEMP rows before checking this
                    # empty window. Timed separately from the gated request.
                    db.execute("DELETE FROM changed")
                    with db:
                        tick = perf_counter_ns()
                        idle_routes = list(db.execute(ROUTES[arm]))
                        ungated_idle_ns = perf_counter_ns() - tick
                    if idle_routes:
                        raise AssertionError("empty change window routed corrections")
                if trial >= warmups:
                    out.write(compact_json({
                        "trial": trial - warmups, "case": case,
                        "sources_changed": len(sources), "dependencies_replaced": len(churn),
                        "expected": len(expected), "routed": len(routed),
                        "route_digest": hashlib.sha256(compact_json(routed)).hexdigest()[:24],
                        "recipient_sessions": len({row[0] for row in routed}),
                        "ungated_idle_ns": ungated_idle_ns, **timing, **counts,
                    }) + b"\n")
        problems = db.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise AssertionError(problems)
        stored = db.execute("SELECT id,session,block_id,seen,pinned FROM dependency ORDER BY id").fetchall()
        workload.next("idle")
        if stored != workload.rows:
            raise AssertionError("stored subscription state differs from reference")
        return {"plans": plans, "rss_high_water_bytes": high_water_rss_bytes(),
                "db_file_bytes": (root / f"{arm}.sqlite").stat().st_size,
                "page_bytes": db.execute("PRAGMA page_size").fetchone()[0],
                "pages": db.execute("PRAGMA page_count").fetchone()[0],
                "journal_mode": db.execute("PRAGMA journal_mode").fetchone()[0],
                "synchronous": db.execute("PRAGMA synchronous").fetchone()[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=ROUTES, required=True)
    parser.add_argument("--sources", type=int, required=True)
    parser.add_argument("--sessions", type=int, required=True)
    parser.add_argument("--fanout", type=int, required=True)
    parser.add_argument("--subscriptions", type=int)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--samples", type=int, default=101)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    subscriptions = args.subscriptions or args.sources
    if not (args.sources >= 100 and 8 <= args.sessions <= subscriptions
            and 1 <= args.fanout <= args.sessions
            and 9 + args.fanout < subscriptions < args.sessions * (args.sources - 4)
            and subscriptions < (args.sources - 4) * (args.sessions - 1)
            and args.samples > 0 and args.warmups >= 0):
        parser.error("invalid fixture or sample dimensions")
    config = Fixture(args.sources, args.sessions, subscriptions, args.fanout)
    with tempfile.TemporaryDirectory(prefix="gb-correction-") as tmp, args.output.open("xb") as out:
        metadata = run(config, args.seed, args.samples, args.warmups, args.arm, Path(tmp), out)
        out.write(compact_json({"meta": {"arm": args.arm, "config": vars(config),
                                         "seed": args.seed, "warmups": args.warmups,
                                         "samples": args.samples, **metadata}}) + b"\n")


if __name__ == "__main__":
    main()
