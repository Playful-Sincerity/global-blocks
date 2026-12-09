"""Replay the committed timing, Markdown and CLI receipts offline."""

import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path

from portable.research.longitudinal import plan


def read_lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def duration(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def scored(rows, key_set):
    selected = {key: rows[key] for key in sorted(key_set)}
    return {
        "n": len(selected),
        "current": sum(row["content_ok"] for row in selected.values()),
        "valid_authority": sum(row["authority_ok"] for row in selected.values()),
        "joint": sum(row["content_ok"] and row["authority_ok"] for row in selected.values()),
        "live": sum(row["live"] is not None for row in selected.values()),
        "problems": {key: row for key, row in selected.items()
                     if not row["content_ok"] or not row["authority_ok"]},
    }


def cost(turns):
    last = {}
    by_stage = defaultdict(lambda: {"cli_seconds": 0.0, "attempts": 0, "errors": 0,
                                    "tokens": {}, "usage_unavailable": 0})
    turns_report = []
    for turn in turns:
        stage = by_stage[turn["stage"]]
        stage["attempts"] += 1
        stage["errors"] += bool(turn["errors"])
        stage["cli_seconds"] += turn["cli_seconds"]
        current = turn.get("raw_usage")
        thread = turn.get("thread_after")
        delta = None
        if current is None or thread is None:
            stage["usage_unavailable"] += 1
        else:
            previous = last.get(thread, {})
            delta = {key: value - previous.get(key, 0) for key, value in current.items()}
            if min(delta.values()) < 0:
                raise ValueError("Token counters decreased on a persistent thread")
            for key, value in delta.items():
                stage["tokens"][key] = stage["tokens"].get(key, 0) + value
            last[thread] = current
        turns_report.append({
            "wave": turn["wave"], "stage": turn["stage"], "cli_seconds": turn["cli_seconds"],
            "errors": turn["errors"], "timeout": turn["timeout"], "exit": turn["exit"],
            "thread": thread, "token_delta": delta,
        })
    return dict(by_stage), turns_report


def summarize(path):
    clock = read_lines(path / "clock.jsonl")
    windows = defaultdict(dict)
    mutations = defaultdict(list)
    for row in clock:
        event = row["event"]
        if event in {"wave_start", "wave_end"}:
            windows[row["wave"]][event] = row
        elif event == "mutation":
            mutations[row["wave"]].append(row)
    done = next((row for row in clock if row["event"] == "complete"), {})
    active_windows = sum(window["wave_end"]["elapsed_seconds"] - window["wave_start"]["elapsed_seconds"]
                         for window in windows.values() if "wave_end" in window)
    summary = {"elapsed_seconds": done.get("elapsed_seconds"), "active_wave_seconds": active_windows,
               "between_wave_seconds": None, "wave_count": len(windows),
               "clock_start": next(row["time"] for row in clock if row["event"] == "clock_start"),
               "clock_complete": done.get("time"), "windows": windows,
               "mutations": mutations, "arms": {}}
    if done:
        summary["between_wave_seconds"] = done["elapsed_seconds"] - active_windows
    batches = defaultdict(list)
    for name in plan.ARMS:
        turns = read_lines(path / f"{name}.turns.jsonl")
        snapshots = read_lines(path / f"{name}.snapshots.jsonl")
        by_stage, turn_cost = cost(turns)
        arm = {"cost": by_stage, "turns": turn_cost, "snapshots": [],
               "threads": sorted({t["thread"] for t in turn_cost if t["thread"]}),
               "classifications": [], "links_by_wave": []}
        first_mutation = next((r for r in snapshots if r["phase"] == "before_mutation"), None)
        cohort = sorted(first_mutation["scores"]) if first_mutation else []
        alder = [key for key in cohort if first_mutation["scores"][key]["source"] == "a"]
        controls = sorted(set(cohort) - set(alder))
        arm["cohort"] = {"alder": alder, "controls": controls}
        for row in snapshots:
            scores = row["scores"]
            score = {"wave": row["wave"], "phase": row["phase"], "time": row["time"],
                     "expanding": scored(scores, scores)}
            if cohort and set(cohort) <= scores.keys():
                score["alder"] = scored(scores, alder)
                score["controls"] = scored(scores, controls)
            arm["snapshots"].append(score)
            if row["phase"] in {"after_write", "after_maintenance"}:
                arm["links_by_wave"].append({
                    "wave": row["wave"], "phase": row["phase"],
                    "links": {key: field["live"] for key, field in scores.items() if field["live"]},
                })
        for turn in turns:
            batches[turn["wave"], turn["stage"]].append(turn)
            if turn["wave"] == 4 and turn["stage"] == "maintenance":
                findings = turn.get("answer", {}).get("findings", {})
                arm["classifications"] = {
                    key: {"expected": value, "observed": findings.get(key),
                          "correct": findings.get(key) == value}
                    for key, value in plan.CLASSIFICATION.items()
                }
        summary["arms"][name] = arm

    summary["batch_wall_seconds"] = [
        {"wave": wave, "stage": stage, "attempts": len(batch),
         "seconds": duration(min(t["start"] for t in batch), max(t["end"] for t in batch))}
        for (wave, stage), batch in sorted(batches.items())
    ]
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    path = parser.parse_args().receipt
    print(json.dumps(summarize(path), indent=2))


if __name__ == "__main__":
    main()
