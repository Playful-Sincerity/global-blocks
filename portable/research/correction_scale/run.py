"""Collect immutable matched-run receipts and summarize discovery and delivery."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from datetime import datetime, timezone
import gzip
from itertools import product, zip_longest
import json
import os
from pathlib import Path
import platform
import random
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from .benchmark import MAX_BYTES, MAX_ITEMS, compact_json, percentile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
HOOK_PATH = REPO / "plugins/global-blocks/hooks-handlers/check-stale.py"
SCALES = {
    1000: (100, 10),
    10000: (500, 100),
    100000: (2000, 1000),
    250000: (5000, 2500),
}
SEEDS = (7301, 9157)
ARMS = ("full_scan", "source_index")
SAMPLE_FIELDS = (
    "publish_ns", "discovery_ns", "delivery_ns", "ack_ns", "total_ns", "ungated_idle_ns",
)


def legacy(output, sources=1000, samples=31):
    """Execute the legacy handler in a wholly synthetic filesystem sandbox."""
    with tempfile.TemporaryDirectory(prefix="gb-legacy-") as tmp:
        home = Path(tmp).resolve()
        readlog = home / "readlog"
        readlog.mkdir()

        def path(number):
            return home / "blocks" / f"blk_{number:026d}"

        def revision(number, version):
            where = path(number)
            versions = where / "versions"
            versions.mkdir(parents=True, exist_ok=True)
            (versions / f"v{version:04d}.md").write_text(f"Synthetic revision {version}\n")
            (where / "meta.json").write_bytes(compact_json({
                "id": where.name, "n": version, "title": f"Synthetic source {number}",
                "origin": "synthetic local",
            }))

        for source in range(sources):
            revision(source, 1)
        (readlog / "scale.jsonl").write_bytes(b"\n".join(
            compact_json({"blk": path(i).name, "v": 1}) for i in range(1, sources - 1)
        ))
        transcript = home / "synthetic.jsonl"
        transcript.write_bytes(b"\n".join(
            compact_json({"content": path(i).name + "@v1"}) for i in range(1, sources)
        ))
        # Leave the last block in the transcript only; its marker is pinned.
        env = os.environ | {"GLOBAL_BLOCKS_HOME": str(home), "GLOBAL_BLOCKS_ROOTS": "",
                            "GLOBAL_BLOCKS_EDGE_WALK": "0", "PYTHONDONTWRITEBYTECODE": "1"}
        payload = compact_json({"session_id": "scale", "hook_event_name": "UserPromptSubmit",
                                "transcript_path": str(transcript)})
        sequence = 0

        def invoke(case, trial, change=None, force_check=False, expected_source=None):
            nonlocal sequence
            if change:
                revision(*change)
                sequence += 1
            (home / "epoch").write_text(str(sequence))
            cmd = [sys.executable, str(HOOK_PATH)]
            if not force_check:
                cmd.append("--on-change-only")
            tick = perf_counter_ns()
            proc = subprocess.run(cmd, env=env, input=payload, capture_output=True, check=True)
            elapsed = perf_counter_ns() - tick
            stdout = proc.stdout.decode()
            notices = stdout.count("you have v")
            if expected_source is None:
                if notices or (stdout and "arrived without passing" not in stdout):
                    raise AssertionError(stdout)
            elif notices != 1 or f'"Synthetic source {expected_source}"' not in stdout:
                raise AssertionError(stdout)
            if proc.stderr:
                raise AssertionError(proc.stderr.decode())
            output.write(compact_json({
                "kind": "legacy_handler_sample", "case": case, "trial": trial,
                "duration_ns": elapsed, "notices": notices, "stdout": stdout,
            }) + b"\n")

        invoke("first_check", 0)
        for trial in range(samples):
            invoke("idle_epoch", trial)
            invoke("idle_full", trial, force_check=True)
            invoke("unrelated_full", trial, change=(0, trial + 2))
        invoke("live_revision", 0, change=(1, 2), expected_source=1)
        with (readlog / "scale.jsonl").open("ab") as fh:
            fh.write(b"\n" + compact_json({"blk": path(1).name, "v": 2}))
        invoke("pinned_transcript_marker", 0, change=(sources - 1, 2), expected_source=sources - 1)
        invoke("same_report_dedup", 0, force_check=True)
        output.write(compact_json({
            "kind": "legacy_metadata", "sources": sources, "logged_live_intent": sources - 2,
            "transcript_markers": sources - 1, "transcript_bytes": transcript.stat().st_size,
        }) + b"\n")


def summarize(output, source_file):
    distributions = defaultdict(list)
    accounting = defaultdict(lambda: defaultdict(int))
    for line in source_file:
        row = json.loads(line)
        if row["kind"] == "legacy_handler_sample":
            key = f"legacy/{row['case']}"
            distributions[(key, "duration_ns")].append(row["duration_ns"])
        elif row["kind"] == "sqlite_sample":
            key = f"{row['scale']}/{row['arm']}/{row['case']}"
            for field in SAMPLE_FIELDS:
                if row[field] is not None:
                    distributions[(key, field)].append(row[field])
            for field in ("routed", "batches", "replays_suppressed", "drops", "duplicates",
                          "missed_routes", "unexpected_routes", "unexpected_deliveries"):
                accounting[key][field] += row.get(field, 0)
            for field in ("max_batch_items", "max_batch_bytes"):
                accounting[key][field] = max(accounting[key][field], row.get(field, 0))
        elif row["kind"] == "sqlite_metadata":
            key = f"{row['scale']}/{row['arm']}"
            peak = row["rss_high_water_bytes"]
            if peak is not None:
                distributions[(key, "rss_high_water_bytes")].append(peak)
    summary = defaultdict(dict)
    for (key, field), values in sorted(distributions.items()):
        summary[key][field] = {
            "n": len(values), "p50": percentile(values, 50), "p95": percentile(values, 95),
            "p99": percentile(values, 99), "max": max(values),
        }
    with output.open("x") as fh:
        json.dump({"distributions": summary, "delivery_accounting": accounting}, fh,
                  indent=2, sort_keys=True)
        fh.write("\n")


def collect(args, output):
    files = [HERE / "benchmark.py", HERE / "run.py", REPO / "portable/engine.py", HOOK_PATH,
             HOOK_PATH.with_name("_resolve.py"), HOOK_PATH.with_name("portal_syntax.py")]
    output.write(compact_json({
        "kind": "run_metadata", "schema": 1, "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "platform": platform.system(),
        "release": platform.release(), "arch": platform.machine(), "sqlite": sqlite3.sqlite_version,
        "host_cpu_count": os.cpu_count(), "cpu": cpu_name(),
        "files_sha256": {str(path.relative_to(REPO)): hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in files},
        "limits": {"items": MAX_ITEMS, "bytes": MAX_BYTES}, "seeds": args.seeds,
        "statistic": "empirical nearest rank over warm measured samples",
    }) + b"\n")
    if not args.skip_legacy:
        legacy(output)
    rng = random.Random(91883)
    blocks = list(product(args.scales, args.seeds))
    rng.shuffle(blocks)
    for scale, seed in blocks:
        sessions, fanout = SCALES[scale]
        order = list(ARMS)
        rng.shuffle(order)
        print(f"{scale:>7} seed {seed}: {' then '.join(order)}", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix="gb-scale-pair-") as tmp:
            for arm in order:
                cmd = [
                    sys.executable, "-m", "portable.research.correction_scale.benchmark",
                    "--arm", arm, "--sources", str(scale), "--sessions", str(sessions),
                    "--fanout", str(fanout), "--seed", str(seed), "--samples", str(args.samples),
                    "--warmups", str(args.warmups), "--output", str(Path(tmp) / arm),
                ]
                subprocess.run(cmd, cwd=REPO, check=True)
            with (Path(tmp) / ARMS[0]).open() as scan, (Path(tmp) / ARMS[1]).open() as indexed:
                for left, right in zip_longest(scan, indexed):
                    a, b = json.loads(left), json.loads(right)
                    if "meta" in a:
                        for sample in (a, b):
                            output.write(compact_json({
                                "kind": "sqlite_metadata", "scale": scale, "run_order": order,
                                **sample["meta"],
                            }) + b"\n")
                        continue
                    fields = ("trial", "case", "expected", "route_digest", "sources_changed",
                              "dependencies_replaced", "recipient_sessions")
                    if any(a[field] != b[field] for field in fields):
                        raise AssertionError((a, b))
                    for arm, sample in zip(ARMS, (a, b)):
                        output.write(compact_json({
                            "kind": "sqlite_sample", "scale": scale, "arm": arm, "seed": seed,
                            **sample,
                        }) + b"\n")


def cpu_name():
    if platform.system() == "Darwin":
        result = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                capture_output=True, text=True)
        return result.stdout.strip() or None
    return platform.processor() or None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True,
                        help="directory for new raw.jsonl.gz and summary.json")
    parser.add_argument("--scales", type=int, nargs="+", default=list(SCALES), choices=SCALES)
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--samples", type=int, default=101)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--skip-legacy", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    raw = args.output / "raw.jsonl.gz"
    summary = args.output / "summary.json"
    if summary.exists():
        parser.error(f"summary already exists: {summary}")
    with raw.open("xb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as out:
        collect(args, out)
    with gzip.open(raw, "rb") as inp:
        summarize(summary, inp)


if __name__ == "__main__":
    main()
