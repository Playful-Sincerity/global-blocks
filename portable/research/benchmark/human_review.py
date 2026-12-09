"""Time an actual human reviewing the synthetic authority cases entirely offline."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from random import Random
import sys
from time import monotonic

from portable.research.benchmark.authority import CASES, CRITERIA, replay

ARMS = ("without_suggestions", "inline_suggestions", "batch_suggestions")
CHOICES = list(CRITERIA)


def choose(previous=None):
    while True:
        raw = input("Choice (Enter keeps the prior choice): " if previous else "Choice: ").strip()
        if previous and not raw:
            return previous
        if raw.isdecimal() and 1 <= int(raw) <= len(CHOICES):
            return CHOICES[int(raw)-1]
        print("Enter one of the numbered choices.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("assignment", type=int, help="nonnegative counterbalanced assignment number")
    p.add_argument("output", type=Path, help="new JSONL receipt path")
    args = p.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        p.error("Run interactively in a terminal with a human reviewer.")
    if args.assignment < 0:
        p.error("Assignment must be nonnegative")
    arm = ARMS[args.assignment % len(ARMS)]
    seed = 1209 + args.assignment // len(ARMS)
    cases = list(CASES)
    Random(seed).shuffle(cases)
    source = Path(__file__).with_name("jev-full.json")
    suggestions = json.loads(source.read_text())["response"]["answers"]
    print("You will review nine synthetic passages, then get one chance to revise each choice.")
    print("Judge which source, if any, should govern the passage in the future. You may ask for review.")
    print("Timing starts when each passage appears and stops when you submit. Breaks between cards are untimed.")
    print("This local file records your choices, assignment and seconds per card. No name is requested.")
    input("Press Enter to begin, or Ctrl-C to exit. ")
    chosen = {}
    seconds = {}
    with args.output.open("x", encoding="utf-8", buffering=1) as f:
        def record(event, **fields):
            f.write(json.dumps(dict(event=event, **fields), ensure_ascii=False)+"\n")
        record("started", arm=arm, assignment=args.assignment, order=cases,
               utc=datetime.now(timezone.utc).isoformat())
        try:
            for stage in ("initial", "review"):
                show_hint = ((stage=="initial" and arm=="inline_suggestions") or
                             (stage=="review" and arm=="batch_suggestions"))
                seconds[stage]=0
                for idx, key in enumerate(cases, start=1):
                    input(f"\n{stage.title()} {idx} of {len(cases)}. Enter when ready. ")
                    started = monotonic()
                    notes, passage, candidate, _ = CASES[key]
                    print(f"\nDocument passage  {passage}\nCandidate source  {candidate or '(none found)'}")
                    print("Editorial record ", notes)
                    if show_hint:
                        print("Optional suggestion ", CRITERIA[suggestions[key]["choice"]])
                    for number, option in enumerate(CHOICES, start=1):
                        mark = " (prior choice)" if chosen.get(key)==option else ""
                        print(f"{number}. {CRITERIA[option]}{mark}")
                    decision = choose(chosen.get(key))
                    elapsed = monotonic()-started
                    seconds[stage]+=elapsed
                    record("decision", stage=stage, case=key, choice=decision, seconds=elapsed, hint=show_hint)
                    chosen[key]=decision
        except (KeyboardInterrupt, EOFError):
            record("incomplete", completed_cases=len(chosen))
            print("\nPartial receipt saved.")
            return
        result = replay(chosen)
        record("completed", review_seconds=seconds, outcomes=result)
    print(f"Saved human review timing and choices to {args.output}.")


if __name__=="__main__":
    main()
