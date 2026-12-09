"""Compare the existing API with a read-only quiet probe and a write-side recheck."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter_ns
from types import SimpleNamespace

from portable.engine import Ref, Store

from . import api_stress
from .api_probe import add_source_arguments, load_api, source_id, witnesses
from .benchmark import compact_json, percentile
from .run import REPO

ARMS = ("baseline", "read_gate")
HOLDINGS_PER_POLLER = 1000
POLLERS = 8
SOURCE_QUERY = """
    SELECT 1
    FROM active_observations o
    JOIN blocks b ON b.id=o.block_id AND b.head > o.revision
    WHERE o.session=?
    LIMIT 1
"""


def read_gate_class(base):
    class ReadGate(base):
        def has_pending(self, session):
            with self.store._transaction(write=False) as db:
                return db.execute(SOURCE_QUERY, (session,)).fetchone() is not None

        def pending(self, session):
            if not isinstance(session, str) or not session:
                raise ValueError("Expected a nonempty identity")
            if not self.has_pending(session):
                return []
            # The read transaction is closed. Treat its result as a hint;
            # the existing write path must resolve the current state again.
            return super().pending(session)

    return ReadGate


def arm_api(api, name):
    if name == "baseline":
        return api
    return SimpleNamespace(ActiveDelivery=read_gate_class(api.ActiveDelivery),
                           read_frame=api.read_frame, MAX_BODY_BYTES=api.MAX_BODY_BYTES)


def publish_checked(store, revision):
    outcome = api_stress.publish(store, revision)
    assert outcome["error"] is None, outcome


def interleavings(api, candidate, root):
    root.mkdir()
    existing = witnesses(candidate, root)
    store, delivery = api_stress.seed(candidate, root / "interleavings.sqlite", ["single"], 1)
    probe = delivery.has_pending

    def poll_across(action, expected_hint):
        def pause(session):
            hint = probe(session)
            assert hint is expected_hint
            action()
            return hint

        delivery.has_pending = pause
        try:
            return delivery.pending("single")
        finally:
            delivery.has_pending = probe

    # WAL readers can finish a quiet poll from committed state while a
    # separate writer already owns writer admission.
    with store._transaction():
        assert not delivery.pending("single")

    assert poll_across(lambda: publish_checked(store, 2), expected_hint=False) == []
    first, = delivery.pending("single")
    assert (first.previous_revision, first.revision) == (1, 2)
    other_handle = api.ActiveDelivery(store)

    def ack_current():
        assert other_handle.acknowledge("single", [first.token]) == 1

    assert poll_across(ack_current, expected_hint=True) == []
    assert other_handle.acknowledge("single", [first.token]) == 0

    publish_checked(store, 3)
    superseded, = delivery.pending("single")
    new, = poll_across(lambda: publish_checked(store, 4), expected_hint=True)
    assert (new.previous_revision, new.revision) == (2, 4)
    assert new.token != superseded.token
    assert delivery.acknowledge("single", [superseded.token]) == 0

    store.create_document("reread", [Ref(source_id(0))])

    def reread():
        assert other_handle.observe("single", api.read_frame(store, "reread")) == 1

    assert poll_across(reread, expected_hint=True) == []
    assert delivery.acknowledge("single", [new.token]) == 0

    publish_checked(store, 5)
    both_read = Barrier(2)

    class Synchronized(candidate.ActiveDelivery):
        def has_pending(self, session):
            assert super().has_pending(session)
            both_read.wait(timeout=10)
            return True

    pair = Synchronized(store)
    with ThreadPoolExecutor(max_workers=2) as pool:
        offers = list(pool.map(pair.pending, ["single", "single"]))
    assert offers[0] == offers[1] and len(offers[0]) == 1
    final, = offers[0]
    assert (final.previous_revision, final.revision) == (4, 5)
    assert delivery.acknowledge("single", [final.token]) == 1
    assert other_handle.acknowledge("single", [final.token]) == 0
    assert delivery.pending("single") == []

    with store._transaction(write=False) as db:
        plan = [row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + SOURCE_QUERY, ("single",))]
    return existing | {"type": "interleavings", "quiet_with_writer_held": True,
                       "publish_after_quiet_probe_seen_next_poll": True,
                       "ack_between_probe_and_recheck": True,
                       "new_head_between_probe_and_recheck": True,
                       "reread_between_probe_and_recheck": True,
                       "concurrent_hits_shared_one_token": True, "query_plan": plan}


def cold_child(args):
    with TemporaryDirectory(prefix="gb-gate-child-") as tmp:
        api, _, _ = load_api(Path(tmp), args.commit, args.expected_sha256)
        cls = arm_api(api, args.arm).ActiveDelivery
        tick = perf_counter_ns()
        store = Store(args.cold_db)
        store_done = perf_counter_ns()
        delivery = cls(store)
        api_done = perf_counter_ns()
        measured = api_stress.poll(delivery, "single", args.previous, args.revision)
        data = {"store_schema_ns": store_done - tick, "delivery_schema_ns": api_done - store_done,
                "poll": measured}
        print(json.dumps(data))


def cold_sample(root, args, source_digest, recorders, versions):
    for holdings in args.scales:
        fixtures = {}
        for name in ARMS:
            for case in ("quiet", "changed"):
                path = root / f"cold-{name}-{case}-{holdings}.sqlite"
                store, _ = api_stress.seed(versions[name], path, ["single"], holdings)
                fixtures[name, case] = (store, 1)
        for trial in range(args.cold_samples):
            order = ARMS if trial % 2 == 0 else ARMS[::-1]
            for case in ("quiet", "changed"):
                for name in order:
                    store, previous = fixtures[name, case]
                    next_revision = trial + 2 if case == "changed" else 2
                    if case == "changed":
                        publish_checked(store, next_revision)
                    command = [
                        sys.executable, "-m", "portable.research.correction_scale.api_read_gate",
                        "--cold-db", str(store.path), "--arm", name, "--previous", str(previous),
                        "--revision", str(next_revision), "--expected-sha256", source_digest,
                    ]
                    if args.commit:
                        command.extend(("--commit", args.commit))
                    tick = perf_counter_ns()
                    result = subprocess.run(command, text=True, capture_output=True, timeout=30)
                    row = {"type": "cold", "holdings": holdings, "trial": trial, "case": case,
                           "subprocess_wall_ns": perf_counter_ns() - tick, "returncode": result.returncode}
                    if result.returncode:
                        row["error"] = result.stderr.strip()
                    else:
                        row.update(json.loads(result.stdout))
                        poll = row["poll"]
                        row["expected_result"] = (poll["kind"] == "quiet" if case == "quiet"
                                                  else poll.get("acknowledged") == 1)
                        if case == "changed" and row["expected_result"]:
                            fixtures[name, case] = (store, next_revision)
                    recorders[name](row)


def distributions(path):
    summary = api_stress.summarize(path)
    counts, timings = Counter(), defaultdict(list)
    with gzip.open(path, "rt") as source:
        for row in map(json.loads, source):
            if row["type"] != "cold":
                continue
            group = f"cold/{row['holdings']}/{row['case']}"
            counts["cold_calls"] += 1
            counts["cold_errors_or_mismatches"] += not row.get("expected_result")
            for key in ("subprocess_wall_ns", "store_schema_ns", "delivery_schema_ns"):
                if key in row:
                    timings[f"{group}/{key}"].append(row[key])
            for key in ("pending_ns", "ack_ns"):
                if key in row.get("poll", {}):
                    timings[f"{group}/{key}"].append(row["poll"][key])
    summary["counts"].update(counts)
    summary["distributions"].update({
        key: {"n": len(values), **{f"p{p}": percentile(values, p) for p in (50, 95, 99)},
              "max": max(values)}
        for key, values in sorted(timings.items())
    })
    return summary


def run(args):
    args.output.mkdir(parents=True, exist_ok=True)
    raw = {name: args.output / f"gate-{name}-raw.jsonl.gz" for name in ARMS}
    summary = args.output / "gate-summary.json"
    if any(path.exists() for path in (*raw.values(), summary)):
        raise FileExistsError("choose a new output directory to preserve prior receipts")
    with TemporaryDirectory(prefix="gb-read-gate-") as tmp, ExitStack() as files:
        root = Path(tmp)
        api, commit, digest = load_api(root, args.commit, args.expected_sha256)
        versions = {name: arm_api(api, name) for name in ARMS}
        recorders = {}
        meta = {
            "type": "metadata", "source_commit": commit, "source_sha256": digest,
            "engine_sha256": hashlib.sha256((REPO / "portable/engine.py").read_bytes()).hexdigest(),
            "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "protocol_sha256": hashlib.sha256(Path(api_stress.__file__).read_bytes()).hexdigest(),
            "sqlite": sqlite3.sqlite_version, "platform": platform.platform(),
            "python": platform.python_version(), "run_at_utc": datetime.now(timezone.utc).isoformat(),
            "scales": args.scales, "trials": args.samples, "warmups": args.warmups,
            "repeat_pairs": args.pairs, "cold_samples_per_case": args.cold_samples,
            "pollers": POLLERS, "holdings_per_poller": HOLDINGS_PER_POLLER,
            "publisher_delay_seconds": api_stress.PUBLISH_DELAY_SECONDS,
            "load_poll_cap": api_stress.MAX_POLLS,
        }
        for name in ARMS:
            stream = files.enter_context(raw[name].open("xb"))
            out = files.enter_context(gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0))
            recorders[name] = lambda row, dest=out: dest.write(compact_json(row) + b"\n")
            recorders[name](meta | {"arm": name})
        recorders["read_gate"](interleavings(api, versions["read_gate"], root / "witnesses"))
        for pair in range(args.pairs):
            order = ARMS if pair % 2 == 0 else ARMS[::-1]
            for name in order:
                print(f"Warm pair {pair + 1}/{args.pairs}, {name}", file=sys.stderr, flush=True)
                directory = root / f"warm-{pair}-{name}"
                directory.mkdir()

                def record(row):
                    recorders[name](row | {"pair": pair})

                for holdings in args.scales:
                    api_stress.single_session(versions[name], directory / f"single-{holdings}.sqlite",
                                              holdings, args.samples, args.warmups, record)
                api_stress.contention(versions[name], directory,
                                      [f"poller-{n}" for n in range(POLLERS)], HOLDINGS_PER_POLLER,
                                      args.samples, args.warmups, record)
        print("Process-cold trials", file=sys.stderr, flush=True)
        cold_sample(root, args, digest, recorders, versions)
    with summary.open("x") as fh:
        json.dump({name: distributions(path) for name, path in raw.items()}, fh,
                  sort_keys=True, indent=2)
        fh.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_source_arguments(parser)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--samples", type=int, default=101)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--pairs", type=int, default=2)
    parser.add_argument("--cold-samples", type=int, default=21)
    parser.add_argument("--scales", nargs="+", type=int, choices=api_stress.SCALES,
                        default=api_stress.SCALES)
    parser.add_argument("--cold-db", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--arm", choices=ARMS, help=argparse.SUPPRESS)
    parser.add_argument("--previous", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--revision", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without Python optimization to enable correctness checks")
    try:
        if args.cold_db:
            cold_child(args)
        else:
            if not args.output or min(args.samples, args.pairs, args.cold_samples) < 1 or args.warmups < 0:
                parser.error("provide an output directory, positive sample counts and nonnegative warmups")
            run(args)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
