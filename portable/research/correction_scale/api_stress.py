"""Measure one large ActiveDelivery session and SQLite publisher contention."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import tempfile
from threading import Barrier, Event
from time import perf_counter_ns, sleep

from portable.engine import Store

from .api_probe import add_source_arguments, load_api, source_id
from .benchmark import compact_json, percentile
from .run import REPO

SCALES = (1_000, 10_000, 100_000)
MAX_POLLS = 100
PUBLISH_DELAY_SECONDS = 0.004


def seed(api, path, sessions, holdings):
    store = Store(path)
    db = store._connect()
    try:
        journal, = db.execute("PRAGMA journal_mode=WAL").fetchone()
        assert journal == "wal"
    finally:
        db.close()
    delivery = api.ActiveDelivery(store)
    with store._transaction() as db:
        db.executemany("INSERT INTO blocks VALUES (?,1)", ((source_id(i),) for i in range(holdings)))
        db.execute("INSERT INTO block_revisions SELECT id, 1, 'synthetic v1' FROM blocks")
        db.executemany(
            "INSERT INTO active_observations (session, block_id, revision, document) VALUES (?,?,1,?)",
            ((session, source_id(i), "seed-document") for session in sessions for i in range(holdings)),
        )
        db.execute("ANALYZE")
    return store, delivery


def publish(store, revision):
    result = {"lock_wait_ns": None, "writer_total_ns": None, "error": None}
    db = store._connect()
    started = perf_counter_ns()
    try:
        db.execute("BEGIN IMMEDIATE")
        result["lock_wait_ns"] = perf_counter_ns() - started
        source = source_id(0)
        cursor = db.execute("UPDATE blocks SET head=? WHERE id=? AND head=?",
                            (revision, source, revision - 1))
        if cursor.rowcount != 1:
            raise sqlite3.IntegrityError("unexpected predecessor")
        db.execute("INSERT INTO block_revisions VALUES (?,?,?)",
                   (source, revision, f"synthetic v{revision}"))
        db.commit()
    except sqlite3.Error as exc:
        result["error"] = str(exc)
        db.rollback()
    finally:
        result["writer_total_ns"] = perf_counter_ns() - started
        db.close()
    return result


def poll(delivery, session, previous, revision):
    start = perf_counter_ns()
    try:
        offers = delivery.pending(session)
    except sqlite3.Error as exc:
        return {"pending_ns": perf_counter_ns() - start, "kind": "poll_error", "error": str(exc)}
    elapsed = perf_counter_ns() - start
    if not offers:
        return {"pending_ns": elapsed, "kind": "quiet"}
    row = {"pending_ns": elapsed, "kind": "offer", "revisions": [offer.revision for offer in offers]}
    item = offers[0]
    if (len(offers) != 1 or item.block_id != source_id(0) or item.previous_revision != previous
            or item.body != f"synthetic v{item.revision}" or item.token is None):
        return row | {"kind": "unexpected_offer"}
    if previous < item.revision < revision:
        return row | {"kind": "earlier_offer"}
    if item.revision != revision:
        return row | {"kind": "unexpected_offer"}
    start = perf_counter_ns()
    try:
        count = delivery.acknowledge(session, [item.token])
    except sqlite3.Error as exc:
        return row | {"kind": "ack_error", "ack_ns": perf_counter_ns() - start, "error": str(exc)}
    return row | {"ack_ns": perf_counter_ns() - start, "acknowledged": count}


def quiet_transaction(api, store):
    sql = []

    class TracedStore(Store):
        def _connect(self):
            db = super()._connect()
            db.set_trace_callback(sql.append)
            return db

    assert api.ActiveDelivery(TracedStore(store.path)).pending("single") == []
    return [statement for statement in sql if statement.startswith("BEGIN")][-1]


def single_session(api, path, holdings, samples, warmups, record):
    store, delivery = seed(api, path, ["single"], holdings)
    record({"type": "quiet_transaction", "holdings": holdings, "sql": quiet_transaction(api, store)})
    for trial in range(samples + warmups):
        revision = trial + 2
        idle = poll(delivery, "single", revision - 1, revision)
        writer = publish(store, revision)
        active = poll(delivery, "single", revision - 1, revision)
        assert idle["kind"] == "quiet" and writer["error"] is None
        assert active.get("acknowledged") == 1, active
        if trial >= warmups:
            record({"type": "single", "holdings": holdings, "trial": trial - warmups,
                    "idle": idle, "active": active})


def worker(delivery, session, previous, revision, barrier, published):
    barrier.wait(timeout=15)
    observations = []
    for _ in range(MAX_POLLS):
        if published.is_set():
            break
        row = poll(delivery, session, previous, revision) | {"phase": "during_publish"}
        observations.append(row)
        if row.get("acknowledged") == 1:
            return observations
        sleep(0.0005)
    if not published.wait(timeout=10):
        return [*observations, {"kind": "commit_timeout", "pending_ns": None}]
    for _ in range(3):
        row = poll(delivery, session, previous, revision) | {"phase": "after_publish"}
        observations.append(row)
        if row.get("acknowledged") == 1:
            break
    return observations


def contention(api, root, sessions, holdings, samples, warmups, record):
    isolated, _ = seed(api, root / "isolated.sqlite", sessions, holdings)
    store, delivery = seed(api, root / "concurrent.sqlite", sessions, holdings)
    isolated_revision = concurrent_revision = 1
    acknowledged = dict.fromkeys(sessions, 1)
    with ThreadPoolExecutor(max_workers=len(sessions)) as pool:
        for trial in range(samples + warmups):
            # Alternate arm order. Each arm has its own identical SQLite fixture.
            order = ("isolated", "concurrent") if trial % 2 == 0 else ("concurrent", "isolated")
            for mode in order:
                if mode == "isolated":
                    writer = publish(isolated, isolated_revision + 1)
                    isolated_revision += writer["error"] is None
                    rows = {}
                else:
                    revision = concurrent_revision + 1
                    gate = Barrier(len(sessions) + 1)
                    published = Event()
                    futures = {name: pool.submit(worker, delivery, name, acknowledged[name],
                                                 revision, gate, published) for name in sessions}
                    gate.wait(timeout=15)
                    sleep(PUBLISH_DELAY_SECONDS)
                    writer = publish(store, revision)
                    concurrent_revision += writer["error"] is None
                    published.set()
                    rows = {name: future.result(timeout=30) for name, future in futures.items()}
                    for name, history in rows.items():
                        if history[-1].get("acknowledged") == 1:
                            acknowledged[name] = revision
                adverse = (writer["error"] is not None or any(
                    not history[-1].get("acknowledged") or any(
                        sample["kind"] in ("poll_error", "ack_error", "unexpected_offer", "commit_timeout")
                        for sample in history
                    ) for history in rows.values()
                ))
                if trial >= warmups or adverse:
                    record({"type": "contention", "mode": mode, "trial": trial - warmups,
                            "revision": isolated_revision if mode == "isolated" else revision,
                            "publisher": writer, "polls": rows, "adverse": adverse})


def summarize(path):
    timings = defaultdict(list)
    counts = Counter()

    def timing(key, value):
        if value is not None:
            timings[key].append(value)

    with gzip.open(path, "rt") as rows:
        for line in rows:
            row = json.loads(line)
            if row["type"] == "single":
                group = f"single/{row['holdings']}"
                timing(f"{group}/idle_pending_ns", row["idle"]["pending_ns"])
                timing(f"{group}/offer_pending_ns", row["active"]["pending_ns"])
                timing(f"{group}/ack_ns", row["active"]["ack_ns"])
            if row["type"] == "contention":
                group = row["mode"]
                writer = row["publisher"]
                counts[f"{group}/writer_errors"] += writer["error"] is not None
                counts[f"{group}/adverse_rounds"] += row["adverse"]
                if row["trial"] >= 0:
                    timing(f"{group}/writer_lock_ns", writer["lock_wait_ns"])
                    timing(f"{group}/writer_total_ns", writer["writer_total_ns"])
                for history in row["polls"].values():
                    counts["concurrent/recipient_rounds"] += 1
                    counts["concurrent/observed_and_acked"] += history[-1].get("acknowledged") == 1
                    counts["concurrent/load_poll_cap_reached"] += sum(
                        item.get("phase") == "during_publish" for item in history
                    ) == MAX_POLLS
                    for poll_row in history:
                        kind = poll_row["kind"]
                        counts[f"concurrent/polls/{kind}"] += 1
                        if row["trial"] >= 0:
                            timing(f"concurrent/{kind}_pending_ns", poll_row["pending_ns"])
                            timing("concurrent/ack_ns", poll_row.get("ack_ns"))
    return {"counts": dict(counts), "distributions": {
        key: {"n": len(values), **{f"p{p}": percentile(values, p) for p in (50, 95, 99)},
              "max": max(values)}
        for key, values in sorted(timings.items())
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_arguments(parser)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scales", type=int, nargs="+", choices=SCALES, default=SCALES)
    parser.add_argument("--samples", type=int, default=101)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--workers", type=int, choices=(8, 16), default=8)
    args = parser.parse_args()
    if not __debug__ or args.samples < 1 or args.warmups < 0:
        parser.error("enable assertions and use positive samples and nonnegative warmups")
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "stress-raw.jsonl.gz"
    summary = args.output / "stress-summary.json"
    if summary.exists():
        parser.error(f"summary already exists: {summary}")
    with tempfile.TemporaryDirectory(prefix="gb-api-stress-") as tmp:
        root = Path(tmp)
        try:
            api, commit, digest = load_api(root, args.commit, args.expected_sha256)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            parser.error(str(exc))
        with raw.open("xb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as out:
            def record(row):
                out.write(compact_json(row) + b"\n")

            record({"type": "metadata", "source_commit": commit, "source_sha256": digest,
                    "engine_sha256": hashlib.sha256((REPO / "portable/engine.py").read_bytes()).hexdigest(),
                    "stress_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "loader_sha256": hashlib.sha256(Path(__file__).with_name("api_probe.py").read_bytes()).hexdigest(),
                    "run_at_utc": datetime.now(timezone.utc).isoformat(), "sqlite": sqlite3.sqlite_version,
                    "platform": platform.platform(), "python": platform.python_version(),
                    "scales": args.scales, "samples": args.samples, "warmups": args.warmups,
                    "workers": args.workers, "holdings_per_worker": 1000,
                    "publisher_delay_seconds": PUBLISH_DELAY_SECONDS, "max_polls": MAX_POLLS})
            for holdings in args.scales:
                single_session(api, root / f"single-{holdings}.sqlite", holdings,
                               args.samples, args.warmups, record)
            sessions = [f"poller-{i}" for i in range(args.workers)]
            contention(api, root, sessions, 1000, args.samples, args.warmups, record)
    with summary.open("x") as fh:
        json.dump(summarize(raw), fh, indent=2, sort_keys=True)
        fh.write("\n")


if __name__ == "__main__":
    main()
