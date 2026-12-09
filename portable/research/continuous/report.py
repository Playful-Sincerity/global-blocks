"""Rescore saved artifacts and verify the transport evidence for a run."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from . import workload as work


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def summarize(rows):
    correct = sum(row["score"]["exact"] for row in rows)
    keys = ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")
    usage = {key: sum(row["usage"][key] for row in rows) for key in keys}
    stats = {
        "attempted": len(rows), "completed_turns": sum(row["status"] == "completed" for row in rows),
        "submitted": sum(row["artifact_exists"] for row in rows), "exact": correct,
        "active_seconds": round(sum(row["elapsed"] for row in rows), 3),
        "token_usage": usage, "uncached_input": usage["inputTokens"] - usage["cachedInputTokens"],
        "gross_tokens_per_correct": round((usage["inputTokens"] + usage["outputTokens"]) / correct, 3)
        if correct else None,
        "correct_policy_fields": {
            scope: sum(row["score"].get("policies", {}).get(scope, False) for row in rows)
            for scope in work.DOCS[:4]
        },
        "action_rows_correct": sum(sum(row["score"].get("actions", {}).values()) for row in rows),
        "action_rows_total": 16 * len(rows),
        "release_lists_correct": sum(row["score"].get("release_first", False) for row in rows),
        "file_calls": sum(row["admitted"] for row in rows),
    }
    return stats


def inspect_arm(path):
    dispatched = records(path / "dispatch.jsonl")
    terminal = {r["ticket"]: r for r in records(path / "turns.jsonl")}
    if [r["ticket"] for r in dispatched] != list(range(1, len(dispatched) + 1)):
        raise ValueError(f"Dispatch receipt gap in {path.name}")
    rows = []
    revisions = dict.fromkeys(work.DOCS, 1)
    for dispatch in dispatched:
        index = dispatch["ticket"]
        artifact = path / "artifacts" / f"{index:03}.json"
        score = work.score(artifact, work.ticket(index), revisions)
        if dispatch["revisions"] != revisions:
            raise ValueError(f"Unexpected source revision sequence at {path.name}/{index}")
        row = terminal.get(index, {
            "ticket": index, "status": "missing_terminal", "elapsed": 0, "admitted": 0,
            "usage": dict.fromkeys(("inputTokens", "cachedInputTokens", "outputTokens",
                                     "reasoningOutputTokens"), 0),
        })
        if "score" in row and row["score"] != score:
            raise ValueError(f"Original and replayed scores differ at {path.name}/{index}")
        rows.append({**row, "artifact_exists": artifact.exists(), "score": score})
        for scope in work.changes(index):
            revisions[scope] += 1

    model = records(path / "model.jsonl")
    tool_parts = {
        r["item"]["id"]: r["item"] for r in model
        if r["item"]["type"] == "dynamicToolCall" and r["item"].get("success")
    }
    prompt_text = {
        r["ticket"]: "\n".join(part["text"] for part in r["item"]["content"] if part["type"] == "text")
        for r in model if r["item"]["type"] == "userMessage"
    }
    observation = records(path / "observation.jsonl")
    reads_by_ticket = {}
    for event in observation:
        part = tool_parts[event["tool_id"]]
        if part["tool"] == "read_policies":
            reads_by_ticket.setdefault(event["ticket"], set()).update(event["observed"])
    acknowledgements = {
        token for event in observation if event["advances"]
        for token in event["acknowledgement_tokens"]
    }
    transcript = []
    for delivery in records(path / "delivery.jsonl"):
        index = delivery["ticket"]
        correction = [json.loads(line) for line in delivery["prompt_context"].splitlines()
                      if line.startswith("{")]
        checks = [
            {"scope": item["document"], "revision": item["revision"],
             "prior_read_with_native_tool_completion": any(
                 item["document"] in scopes for number, scopes in reads_by_ticket.items()
                 if number < index
             ),
             "acknowledged": item["token"] in acknowledgements,
             "policy_field_correct": rows[index - 1]["score"].get("policies", {}).get(item["document"], False),
             "same_turn_reread": item["document"] in reads_by_ticket.get(index, set())}
            for item in correction
        ]
        transcript.append({"ticket": index,
                           "native_user_message_contains_correction": delivery["prompt_context"]
                           in prompt_text.get(index, ""), "checks": checks})

    return rows, {
        "terminal": next(iter(records(path / "end.jsonl")), None),
        "all": summarize(rows),
        "pre_change": summarize(rows[:work.FIRST_CHANGE]),
        "after_change": summarize([r for r in rows if work.changes(r["ticket"] - 1)]),
        "source_changes": records(path / "source.jsonl"),
        "delivery": transcript,
        "native_policy_read_counts": dict(Counter(
            scope for scopes in reads_by_ticket.values() for scope in scopes)),
        "tickets_with_both_live_scopes_reread": sum(
            set(work.SITES) <= scopes for scopes in reads_by_ticket.values()),
    }


def report(directory):
    arms = ("baseline", "corrections")
    inspected = {name: inspect_arm(directory / name) for name in arms}
    count = min(len(rows) for rows, _ in inspected.values())
    cert = {name: stats for name, (_, stats) in inspected.items()}
    for name, (rows, _) in inspected.items():
        cert[name]["matched"] = summarize(rows[:count])
        cert[name]["unmatched"] = summarize(rows[count:])
    pairs = Counter(
        f"{'correct' if baseline['score']['exact'] else 'wrong'}/"
        f"{'correct' if treated['score']['exact'] else 'wrong'}"
        for baseline, treated in zip(*(inspected[name][0] for name in arms))
    )
    return {
        "manifest": json.loads((directory / "manifest.json").read_text()),
        "matched_tickets": count,
        "paired_outcomes_baseline_then_corrections": dict(sorted(pairs.items())),
        "arms": cert,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    json.dump(report(args.directory), sys.stdout, indent=2, sort_keys=True)
    print()


if __name__ == "__main__":
    main()
