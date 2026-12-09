"""Measure public calls on the standalone ActiveDelivery API, with synthetic input."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from portable.engine import Ref, Store, Text

from .benchmark import Fixture, Workload, block_id, compact_json, fixture_rows, percentile
from .run import REPO, SCALES

CASES = ("idle", "unrelated", "pins_only", "single", "hot", "burst", "reread")
API_PATH = Path("portable/active_delivery.py")


def add_source_arguments(parser):
    parser.add_argument("--commit", help="load the API source from this Git revision")
    parser.add_argument("--expected-sha256", help="require this SHA-256 before loading the API")


def load_api(directory, commit=None, expected_sha256=None):
    resolved = None
    if commit is None:
        data = (REPO / API_PATH).read_bytes()
    else:
        resolved = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", commit + "^{commit}"],
            cwd=REPO, text=True,
        ).strip()
        data = subprocess.check_output(["git", "show", f"{resolved}:{API_PATH.as_posix()}"],
                                       cwd=REPO)
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256.lower():
        raise ValueError(f"ActiveDelivery source SHA-256 is {digest}, expected {expected_sha256}")
    path = directory / API_PATH.name
    path.write_bytes(data)
    spec = importlib.util.spec_from_file_location("gb_scale_delivery_dependency", path)
    api = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = api
    spec.loader.exec_module(api)
    return api, resolved, digest


def source_id(index):
    number = int(index[1:]) if isinstance(index, str) else index
    return f"blk_{number:026d}"


def session_id(number):
    return f"synthetic-session-{number:05d}"


def advance(store, changes):
    with store._transaction() as db:
        db.executemany("UPDATE blocks SET head = head + 1 WHERE id=?", ((x,) for x in changes))
        for source in changes:
            head, = db.execute("SELECT head FROM blocks WHERE id=?", (source,)).fetchone()
            db.execute("INSERT INTO block_revisions VALUES (?, ?, ?)",
                       (source, head, f"Synthetic body at revision {head}\n"))


def observe_document(api, delivery, store, session, document, parts):
    store.create_document(document, parts)
    frame = api.read_frame(store, document)
    return delivery.observe(session, frame, document=document)


def witnesses(api, root):
    store = Store(root / "witnesses.sqlite")
    live, pin, large = (source_id(i) for i in range(3))
    for source in (live, pin, large):
        store.create_block(source, "Synthetic v1\n")
    delivery = api.ActiveDelivery(store)
    assert observe_document(api, delivery, store, "A", "live", [Ref(live)]) == 1
    assert observe_document(api, delivery, store, "A", "pin", [Ref(pin, 1)]) == 0
    try:
        delivery.observe("partial", api.read_frame(store, "live")[:-20])
    except ValueError:
        pass
    else:
        raise AssertionError("truncated frame was accepted")

    advance(store, [live, pin])
    first, = delivery.pending("A")
    assert (first.block_id, first.previous_revision, first.revision) == (live, 1, 2)
    # Client loses one response, reopens, obtains the same offer and sends
    # acknowledgements from both a wrong session and the intended session.
    reopened = api.ActiveDelivery(Store(store.path))
    assert reopened.pending("A") == [first]
    assert reopened.pending("partial") == []
    assert reopened.pending("B") == []
    assert reopened.acknowledge("B", [first.token]) == 0
    advance(store, [live])
    second, = reopened.pending("A")
    assert (second.previous_revision, second.revision) == (1, 3)
    assert reopened.acknowledge("A", [first.token]) == 0
    assert reopened.acknowledge("A", [second.token]) == 1
    assert reopened.acknowledge("A", [second.token]) == 0
    assert reopened.pending("A") == []

    assert observe_document(api, delivery, store, "A", "oversized", [Ref(large)]) == 1
    body = "é" * (api.MAX_BODY_BYTES // 2 + 1)
    with store._transaction() as db:
        db.execute("UPDATE blocks SET head=2 WHERE id=?", (large,))
        db.execute("INSERT INTO block_revisions VALUES (?,2,?)", (large, body))
    oversized, = reopened.pending("A")
    assert (oversized.revision, oversized.body, oversized.token) == (2, None, None)
    assert reopened.observe("A", api.read_frame(store, "oversized")) == 1
    assert reopened.pending("A") == []
    return {
        "kind": "api_witnesses", "pin_observations": 0, "partial_frame_rejected": True,
        "unchanged_offer_after_reopen": True, "cross_session_ack_count": 0,
        "superseded_offer_ack_count": 0, "duplicate_ack_count": 0,
        "oversized_body_bytes": len(body.encode("utf-8")), "oversized_requires_reread": True,
    }


def seed_database(api, root, config, rows):
    store = Store(root / f"api-{config.sources}.sqlite")
    db = store._connect()
    try:
        journal_mode, = db.execute("PRAGMA journal_mode=WAL").fetchone()
    finally:
        db.close()
    delivery = api.ActiveDelivery(store)
    with store._transaction() as db:
        db.executemany("INSERT INTO blocks VALUES (?,1)",
                       ((source_id(i),) for i in range(config.sources + 12)))
        db.execute("INSERT INTO block_revisions SELECT id, 1, 'Synthetic body at revision 1' FROM blocks")
        # Explicitly bulk-load only live rows. Public frame ingestion, pin
        # filtering and partial-read rejection are exercised in witnesses().
        db.executemany("""
            INSERT INTO active_observations (session, block_id, revision, document)
            VALUES (?,?,1,?)
            """, ((session_id(session), source_id(source), "seeded-document")
                  for _, session, source, _, pinned in rows if not pinned))
        db.execute("ANALYZE")
    overflow = [source_id(config.sources + i) for i in range(12)]
    count = observe_document(api, delivery, store, session_id(0), "burst-document",
                             [part for source in overflow for part in (Ref(source), Text("\n\n"))])
    return store, delivery, overflow, journal_mode, count


def explain(api, store):
    sql = []

    class TracedStore(Store):
        def _connect(self):
            db = super()._connect()
            db.set_trace_callback(sql.append)
            return db

    api.ActiveDelivery(TracedStore(store.path)).pending(session_id(0))
    pending = next(query for query in sql if "SELECT o.block_id" in query)
    with store._transaction(write=False) as db:
        return [row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + pending)]


def sample_session(api, delivery, session, expected, retry):
    batches = []
    got = []
    seen_tokens = set()
    replay_ns = 0
    duplicates_suppressed = 0
    while True:
        tick = perf_counter_ns()
        offers = delivery.pending(session)
        pending_ns = perf_counter_ns() - tick
        if not offers:
            if batches:
                break
            return {"pending_ns": pending_ns, "payload_bytes": 0, "items": 0,
                    "ack_ns": 0, "replay_ns": 0, "duplicate_acks_suppressed": 0,
                    "max_batch_items": 0, "max_batch_body_bytes": 0, "batches": 0,
                    "quiet_after_drain_ns": None}
        assert len(offers) <= api.BATCH_SIZE
        tokens = [item.token for item in offers]
        assert all(tokens) and len(set(tokens)) == len(tokens)
        assert not (set(tokens) & seen_tokens)
        seen_tokens.update(tokens)
        assert all(item.body == f"Synthetic body at revision {item.revision}\n" for item in offers)
        payload = compact_json([asdict(item) for item in offers])
        bodies = sum(len(item.body.encode("utf-8")) for item in offers)
        assert all(len(item.body.encode("utf-8")) <= api.MAX_BODY_BYTES for item in offers)
        if retry and not batches:
            tick = perf_counter_ns()
            repeated = delivery.pending(session)
            replay_ns += perf_counter_ns() - tick
            assert repeated == offers
        tick = perf_counter_ns()
        acknowledged = delivery.acknowledge(session, tokens)
        ack_ns = perf_counter_ns() - tick
        assert acknowledged == len(offers)
        if retry and not batches:
            tick = perf_counter_ns()
            duplicate_acks = delivery.acknowledge(session, tokens)
            replay_ns += perf_counter_ns() - tick
            assert duplicate_acks == 0
            duplicates_suppressed += len(tokens)
        got.extend((item.block_id, item.previous_revision, item.revision) for item in offers)
        if len(got) > len(expected):
            raise AssertionError((session, "more offers than expected", got, expected))
        batches.append((pending_ns, ack_ns, len(payload), len(offers), bodies))
    assert Counter(got) == Counter(expected), (session, got, expected)
    return {
        "pending_ns": sum(batch[0] for batch in batches),
        "ack_ns": sum(batch[1] for batch in batches),
        "payload_bytes": sum(batch[2] for batch in batches), "items": len(got),
        "max_batch_items": max(batch[3] for batch in batches),
        "max_batch_body_bytes": max(batch[4] for batch in batches),
        "batches": len(batches), "replay_ns": replay_ns,
        "duplicate_acks_suppressed": duplicates_suppressed, "quiet_after_drain_ns": pending_ns,
    }


def measure(api, root, scale, seed, output):
    sessions, fanout = SCALES[scale]
    config = Fixture(scale, sessions, scale, fanout)
    rows = fixture_rows(config, seed)
    workload = Workload(config, rows, seed)
    store, delivery, overflow, journal, overflow_count = seed_database(api, root, config, rows)
    assert overflow_count == len(overflow)
    assert source_id(block_id(0)) not in {source_id(row[2]) for row in rows}
    plan = explain(api, store)
    assert any("session=?" in line and "active_observations" in line for line in plan), plan
    groups = defaultdict(list)
    for case in CASES:
        # The repeatable fixture model advances known revisions. For 'reread',
        # the recipient records a real read of the new head before polling.
        changes, _, expected_rows = workload.next("hot" if case == "reread" else case)
        expected = defaultdict(list)
        for session, source, seen, revision in expected_rows:
            expected[session_id(session)].append((source_id(source), seen, revision))
        if case == "burst":
            expected[session_id(0)].extend((source, 1, 2) for source in overflow)
        if changes:
            advance(store, [source_id(change) for change in changes]
                    + (overflow if case == "burst" else []))

        reread_count = 0
        if case == "reread":
            hot_source = source_id(3)
            store.create_document("hot-document", [Ref(hot_source)])
            frame = api.read_frame(store, "hot-document")
            for session in sorted(expected)[:min(64, fanout)]:
                assert delivery.observe(session, frame) == 1
                del expected[session]
                reread_count += 1

        for session in range(sessions):
            key = session_id(session)
            wanted = expected.get(key, ())
            result = sample_session(api, delivery, key, wanted, retry=case == "hot" and bool(wanted))
            if result["items"] != len(wanted):
                raise AssertionError((key, wanted, result))
            result.update(kind="api_sample", scale=scale, case=case, session=session,
                          expected=len(wanted))
            groups[(case, bool(wanted))].append(result)
            output.write(compact_json(result) + b"\n")

        output.write(compact_json({
            "kind": "api_event", "scale": scale, "case": case, "sources_changed":
                len(changes) + (len(overflow) if case == "burst" else 0),
            "reread_before_poll": reread_count, "expected_items": sum(map(len, expected.values())),
        }) + b"\n")
    output.write(compact_json({
        "kind": "api_metadata", "scale": scale, "seed": seed, "sessions": sessions,
        "base_sources": scale, "extra_burst_sources": len(overflow), "fixture_subscriptions": scale,
        "seeded_live": sum(not row[-1] for row in rows), "excluded_pins": sum(row[-1] for row in rows),
        "explain": plan, "journal_mode": journal, "sqlite": sqlite3.sqlite_version,
    }) + b"\n")
    summary = {}
    for (case, stale), samples in groups.items():
        quantiles = {}
        for field in ("pending_ns", "ack_ns", "replay_ns", "quiet_after_drain_ns"):
            values = [sample[field] for sample in samples if sample[field]]
            if values:
                quantiles[field] = {f"p{p}": percentile(values, p) for p in (50, 95, 99)}
        summary[f"{case}/{'stale' if stale else 'quiet'}"] = {
            "sessions": len(samples), "items": sum(sample["items"] for sample in samples),
            "max_batch_items": max(sample["max_batch_items"] for sample in samples),
            "max_batch_body_bytes": max(sample["max_batch_body_bytes"] for sample in samples),
            "replayed_acks_suppressed": sum(sample["duplicate_acks_suppressed"] for sample in samples),
            "quantiles": quantiles,
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if not __debug__:
        parser.error("run without Python optimization so correctness assertions execute")
    add_source_arguments(parser)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scales", nargs="+", type=int, choices=SCALES, default=list(SCALES))
    parser.add_argument("--seed", type=int, default=7301)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="gb-delivery-scale-") as tmp:
        root = Path(tmp)
        try:
            api, commit, digest = load_api(root, args.commit, args.expected_sha256)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            parser.error(str(exc))
        receipt = args.output / "api-raw.jsonl.gz"
        summary_file = args.output / "api-summary.json"
        if summary_file.exists():
            parser.error(f"summary already exists: {summary_file}")
        with receipt.open("xb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb",
                                                         mtime=0) as out:
            meta = {"kind": "api_provenance", "source_commit": commit, "source_sha256": digest,
                    "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "fixture_sha256": hashlib.sha256(Path(__file__).with_name("benchmark.py").read_bytes()).hexdigest(),
                    "run_at_utc": datetime.now(timezone.utc).isoformat(),
                    "python": platform.python_version(), "platform": platform.platform(),
                    "batch_size": api.BATCH_SIZE, "max_body_bytes": api.MAX_BODY_BYTES}
            out.write(compact_json(meta) + b"\n")
            out.write(compact_json(witnesses(api, root)) + b"\n")
            summary = {}
            for scale in args.scales:
                print(f"ActiveDelivery {scale} subscriptions", file=sys.stderr, flush=True)
                summary[scale] = measure(api, root, scale, args.seed, out)
        with summary_file.open("x") as fh:
            json.dump({"provenance": meta, "scales": summary}, fh, indent=2, sort_keys=True)
            fh.write("\n")


if __name__ == "__main__":
    main()
