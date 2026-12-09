"""Separate, bounded follow-up with fresh sessions on the next unseen matched tickets."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import monotonic
import argparse
import json
import subprocess

from . import report, run
from . import workload as work

MAX_TICKETS = 36
MAX_EXTENSION_SECONDS = 420
NAMES = ("baseline", "corrections")


class ContinuationArm(run.Arm):
    def seed(self, cutoff):
        for index in range(1, cutoff + 1):
            self.source_change(index)
        source_log = self.root / "source.jsonl"
        if source_log.exists():
            source_log.rename(self.root / "seed-source.jsonl")

    def continue_queue(self, command, start, target):
        rpc = None
        try:
            rpc = run.Transport(command, self.root)
            self.initialize(rpc)
            for index in range(start, min(work.COUNT + 1, start + MAX_TICKETS)):
                self.index = index
                self.turn(rpc)
                if self.reason:
                    break
                self.source_change(index)
                self.reason = self.limit()
                if self.reason:
                    break
                if self.active >= target:
                    self.reason = "remaining active-time target"
                    break
            self.reason = self.reason or "extension ticket limit"
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            self.reason = f"{type(exc).__name__}: {exc}"
        finally:
            if rpc:
                rpc.close()
        terminal = {"arm": self.name, "thread_id": getattr(self, "thread_id", None),
                    "reason": self.reason, "attempted": self.attempted, "completed": self.completed,
                    "active_seconds": round(self.active, 6), "usage": self.usage,
                    "observed_steps": self.steps, "admitted_file_calls": self.tool_calls}
        self.log("end", **terminal)
        return terminal


def start_extension(primary, output):
    # A separate interpreter uses these reduced thresholds. The primary runner and receipts
    # retain their prespecified limits.
    run.ARM_TOOLS = 180
    run.MODEL_STEPS = 160
    run.INPUT_LIMIT = 1_500_000
    run.UNCACHED_LIMIT = 350_000
    run.OUTPUT_LIMIT = 17_000
    ending = {row["arm"]: row for row in json.loads((primary / "end.json").read_text())}
    targets = {name: max(0, run.TARGET - ending[name]["active_seconds"]) for name in NAMES}
    first = max(ending[name]["attempted"] for name in NAMES) + 1
    if not 1 <= first <= work.COUNT or not all(0 < target <= MAX_EXTENSION_SECONDS
                                               for target in targets.values()):
        raise ValueError(f"Continuation settings require two bounded shortfalls: {targets}, start {first}")
    adapter, delivery_commit, hashes = run.load_adapter()
    output.mkdir()
    tickets = output / "tickets"
    work.initialize_files(tickets)
    manifest = {
        "label": "Separate exploratory continuation, fresh participant identities",
        "implementation": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "primary_manifest_sha256": sha256((primary / "manifest.json").read_bytes()).hexdigest(),
        "primary_terminal_sha256": sha256((primary / "end.json").read_bytes()).hexdigest(),
        "primary_thread_ids": {name: report.records(primary/name/"thread.jsonl")[0]["thread_id"]
                               for name in NAMES},
        "started_at": run.stamp(), "first_ticket": first, "target_active_seconds": targets,
        "model": run.MODEL, "effort": run.EFFORT, "maximum_tickets": MAX_TICKETS,
        "arm_file_call_cap": run.ARM_TOOLS, "turn_file_call_cap": run.TURN_TOOLS,
        "provider_step_threshold": run.MODEL_STEPS, "input_threshold": run.INPUT_LIMIT,
        "uncached_input_threshold": run.UNCACHED_LIMIT, "output_threshold": run.OUTPUT_LIMIT,
        "turn_timeout_seconds": run.TURN_TIMEOUT, "delivery_commit": delivery_commit,
        "delivery_hashes": hashes,
    }
    (output / "manifest.json").write_text(work.dump(manifest) + "\n")
    arms = [ContinuationArm(output, name, tickets, adapter) for name in NAMES]
    for arm in arms:
        arm.seed(first - 1)
    command = run.codex_command()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(arm.continue_queue, command, first, targets[arm.name]) for arm in arms]
        terminal = [future.result() for future in futures]
    (output / "end.json").write_text(work.dump(terminal) + "\n")
    print(json.dumps(terminal, indent=2))


def rescore(output):
    manifest = json.loads((output / "manifest.json").read_text())
    first = manifest["first_ticket"]
    by_arm = {}
    for name in NAMES:
        folder = output / name
        turns = report.records(folder / "turns.jsonl")
        revisions = dict.fromkeys(work.DOCS, 1)
        for index in range(1, first):
            for scope in work.changes(index):
                revisions[scope] += 1
        for index, row in enumerate(turns, first):
            if row["ticket"] != index:
                raise ValueError(f"Continuation ticket gap in {name}")
            actual = folder / "artifacts" / f"{index:03}.json"
            check = work.score(actual, work.ticket(index), revisions)
            if check != row["score"]:
                raise ValueError(f"Continuation score mismatch for {name}/{index}")
            for scope in work.changes(index):
                revisions[scope] += 1
        by_arm[name] = turns
    common = min(map(len, by_arm.values()))
    terminal = {row["arm"]: row for row in json.loads((output / "end.json").read_text())}
    return {"manifest": manifest, "matched_tickets": common, "arms": {
        name: {"terminal": terminal[name], "all": report.summarize(rows),
               "matched": report.summarize(rows[:common]), "unmatched": report.summarize(rows[common:])}
        for name, rows in by_arm.items()
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--primary", type=Path, help="Run a separate bounded continuation from this primary run")
    args = parser.parse_args()
    if args.primary:
        start_extension(args.primary.resolve(), args.output.resolve())
    else:
        print(json.dumps(rescore(args.output.resolve()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
