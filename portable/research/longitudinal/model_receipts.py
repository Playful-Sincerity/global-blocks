"""Extract only the requested benchmark threads' model, usage and terminal events."""

import argparse
import json
from pathlib import Path

from portable.research.longitudinal import plan
from portable.research.longitudinal.summarize import read_lines


def filtered_rollout(path):
    contexts = []
    for row in read_lines(path):
        payload = row["payload"]
        event = payload.get("type")
        if row["type"] == "turn_context":
            contexts.append({"time": row["timestamp"], "model": payload.get("model"),
                             "effort": payload.get("effort"), "token_counts": []})
        elif row["type"] == "event_msg" and contexts:
            if event == "token_count" and payload.get("info"):
                info = payload["info"]
                contexts[-1]["token_counts"].append({
                    "time": row["timestamp"], "cumulative": info.get("total_token_usage"),
                    "last_request": info.get("last_token_usage"),
                })
            elif event in {"task_complete", "turn_aborted"}:
                contexts[-1]["terminal"] = {"type": event, "time": row["timestamp"]}
    return contexts


def attest(receipt, session_dir):
    attestations = {}
    for name in plan.ARMS:
        turns = read_lines(receipt / f"{name}.turns.jsonl")
        threads = {turn.get("thread_after") for turn in turns} - {None}
        attestations[name] = []
        for thread in sorted(threads):
            candidates = list(session_dir.glob(f"rollout-*-{thread}.jsonl"))
            if len(candidates) != 1:
                raise ValueError(f"Missing or ambiguous rollout for {name}: {thread}")
            contexts = filtered_rollout(candidates[0])
            cli = [turn for turn in turns if turn.get("thread_after") == thread]
            if len(contexts) != len(cli):
                raise ValueError(f"{name}: rollout and CLI context counts differ")
            for context, turn in zip(contexts, cli, strict=True):
                context["wave"] = turn["wave"]
                context["stage"] = turn["stage"]
                if "raw_usage" in turn and context["token_counts"]:
                    cumulative = context["token_counts"][-1]["cumulative"] or {}
                    if any(cumulative.get(key) != value for key, value in turn["raw_usage"].items()):
                        raise ValueError(f"{name}: cumulative token counters differ")
            attestations[name].append({"thread": thread, "contexts": contexts})
    return attestations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("session_date_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(attest(args.receipt, args.session_date_dir), indent=2))


if __name__ == "__main__":
    main()
