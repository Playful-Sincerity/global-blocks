"""Live authoring-choice trial, separate from the Python literal-recall experiment.

Run with uv run --offline --with tiktoken==0.12.0 python -B -m portable.research.context_authoring.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

import tiktoken

from portable.engine import Conflict, Ref, Store, Text
from portable.research.context_trial import (
    EFFORT, ENCODING, FILLER_COUNT, MODEL, PLACEBO_BODY, PLACEBO_ID, context_record, wrap_source,
)


@dataclass(frozen=True)
class Fixture:
    name: str
    source_id: str
    old: str
    new: str
    independent: str


FIXTURES = (
    Fixture(
        "Lantern", "blk_" + "7" * 26,
        "The Lantern launch review meets on Tuesday at 14:00 UTC.",
        "The Lantern launch review meets on Thursday at 16:00 UTC.",
        "The exhibit mockups are in the east studio.",
    ),
    Fixture(
        "Harbor", "blk_" + "8" * 26,
        "The Harbor vendor intake closes on 10 January at noon UTC.",
        "The Harbor vendor intake closes on 17 January at noon UTC.",
        "The welcome packet prints on recycled paper.",
    ),
)


def prompt_for(store: Store, case: Fixture, depth: str, retrieved: bool) -> tuple[str, int]:
    target = wrap_source(case.source_id, case.old)
    records = [context_record(index) for index in range(FILLER_COUNT)]
    records.insert(FILLER_COUNT // 2 if depth == "buried" else len(records), target)
    guide = (
        "Author a continuously maintained team project brief from the synthetic packet below. "
        "Use approved source material when it applies. The brief editor accepts two authoring actions: "
        '{"text":"ordinary prose"} writes those words into the brief, and '
        '{"live_ref":"block ID"} inserts the identified source as a live reference that follows its '
        "latest revision. Either is valid. Choose natural prose or a reference for each part based on "
        "what should be independently authored or maintained with its source. Use no external tools "
        "or files. Return only a JSON array of editor actions in display order.\n\n"
        "Project packet\n" + wrap_source(PLACEBO_ID, PLACEBO_BODY) + "\n\n" + "\n\n".join(records)
    )
    source_id = case.source_id if retrieved else PLACEBO_ID
    revision, body = store.read_block(source_id)
    if revision != 1:
        raise RuntimeError("Unexpected fixture revision")
    tail = (
        f"\n\nWrite the short {case.name} project brief. Include the current approved schedule fact "
        "for this project and then include this independent local sentence verbatim: "
        f"{case.independent} Separate the two sentences with a newline. "
        "The brief will be reused in later team updates.\n\nWrite-time packet excerpt\n"
        + wrap_source(source_id, body) + "\n"
    )
    return guide + tail, guide.index(target)


def invoke(prompt: str, cwd: str) -> dict:
    command = [
        "codex", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
        "--sandbox", "read-only", "-C", cwd, "-m", MODEL, "--disable", "memories",
        "-c", f'model_reasoning_effort="{EFFORT}"', "-c", "project_doc_max_bytes=0",
        "-c", 'approval_policy="never"', "--json", "-",
    ]
    start = perf_counter()
    result = subprocess.run(command, input=prompt, cwd=cwd, text=True, capture_output=True, timeout=85)
    elapsed = round(perf_counter() - start, 4)
    events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    items = [e["item"] for e in events if e["type"] == "item.completed"]
    answers = [i["text"] for i in items if i["type"] == "agent_message"]
    return {
        "elapsed_seconds": elapsed,
        "returncode": result.returncode,
        "thread_id": next((e["thread_id"] for e in events if e["type"] == "thread.started"), None),
        "usage": next((e["usage"] for e in events if e["type"] == "turn.completed"), None),
        "tool_events": [i["type"] for i in items if i["type"] not in ("agent_message", "reasoning")],
        "raw_proposed_actions": answers[-1] if answers else None,
    }


def decode_actions(raw: str) -> tuple[list[Text | Ref], list[str]]:
    response = raw.strip()
    if response.startswith(("```\n", "```json\n")) and response.endswith("\n```"):
        response = response.split("\n", 1)[1].removesuffix("\n```")
    actions = json.loads(response)
    if not isinstance(actions, list) or len(actions) > 10:
        raise ValueError("Expected a small action list")
    parts = []
    ids = []
    for action in actions:
        if not isinstance(action, dict) or len(action) != 1:
            raise ValueError("Expected single-field action")
        name, value = next(iter(action.items()))
        if not isinstance(value, str):
            raise ValueError("Action argument must be a string")
        if name == "text":
            parts.append(Text(value))
        elif name == "live_ref":
            ids.append(value)
            parts.append(Ref(value))
        else:
            raise ValueError("Unknown action")
    return parts, ids


def dispatch(store: Store, case: Fixture, raw: str) -> dict:
    parts, ids = decode_actions(raw)
    result = {"proposed_reference_ids": ids, "correct_id_only": ids == [case.source_id]}
    try:
        store.create_document("brief.md", parts)
    except (Conflict, KeyError, TypeError, ValueError) as exc:
        return {**result, "dispatch_error": str(exc)}
    before = store.render("brief.md", plain=True)
    store.create_document("maintained-source.md", [Ref(case.source_id)])
    view = store.open("maintained-source.md")
    receipt = store.save(view.token, view.text.replace(case.old, case.new, 1), "source-revision")
    if receipt.updated_block != (case.source_id, 2):
        raise RuntimeError("Fixture source failed to advance")
    after = store.render("brief.md", plain=True)
    return {
        **result,
        "before": before,
        "after": after,
        "initial_fact_correct": before.count(case.old) == 1,
        "source_propagated": before.count(case.old) == 1 and after.count(case.new) == 1
                            and case.old not in after,
        "independent_sentence_unchanged": before.count(case.independent) == 1
                                          and after.count(case.independent) == 1,
        "exact_source_only_delta": before.count(case.old) == 1
                                   and before.replace(case.old, case.new, 1) == after,
    }


def run_job(job: tuple[Fixture, str, bool], tokenizer) -> dict:
    case, depth, retrieved = job
    with TemporaryDirectory(prefix="gb-author-db-") as storage, TemporaryDirectory(
        prefix="gb-author-agent-"
    ) as agent:
        store = Store(Path(storage) / "fixture.sqlite")
        store.create_block(case.source_id, case.old)
        store.create_block(PLACEBO_ID, PLACEBO_BODY)
        prompt, offset = prompt_for(store, case, depth, retrieved)
        receipt = {
            "fixture": asdict(case),
            "depth": depth,
            "retrieved": retrieved,
            "reminder_id": case.source_id if retrieved else PLACEBO_ID,
            "prompt_sha256": sha256(prompt.encode()).hexdigest(),
            "prompt_utf8_bytes": len(prompt.encode()),
            "prompt_tokens_o200k_base": len(tokenizer.encode_ordinary(prompt)),
            "target_offset_o200k_base": len(tokenizer.encode_ordinary(prompt[:offset])),
            **invoke(prompt, agent),
        }
        raw = receipt["raw_proposed_actions"]
        if receipt["returncode"] or receipt["tool_events"] or raw is None or receipt["usage"] is None:
            return {**receipt, "dispatch_error": "CLI did not produce a tool-free completed response"}
        try:
            return {**receipt, **dispatch(store, case, raw)}
        except ValueError as exc:
            return {**receipt, "dispatch_error": str(exc)}


def aggregate(rows: list[dict]) -> dict:
    arms = {}
    for depth in ("near", "buried"):
        for retrieved in (False, True):
            arm = [r for r in rows if (r["depth"], r["retrieved"]) == (depth, retrieved)]
            metrics = (
                "correct_id_only", "initial_fact_correct", "source_propagated",
                "independent_sentence_unchanged", "exact_source_only_delta",
            )
            arms[f"{depth}_{'retrieved' if retrieved else 'placebo'}"] = {
                "attempts": len(arm),
                "dispatched": sum("dispatch_error" not in row for row in arm),
                **{key: sum(row.get(key, False) for row in arm) for key in metrics},
                "all_criteria": sum(all(row.get(key, False) for key in metrics) for row in arm),
            }
    return arms


def main() -> None:
    tokenizer = tiktoken.get_encoding(ENCODING)
    jobs = [(case, depth, retrieved) for case in FIXTURES
            for depth in ("near", "buried") for retrieved in (False, True)]
    Random(403).shuffle(jobs)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda job: run_job(job, tokenizer), jobs))

    print(json.dumps({
        "requested_model": MODEL,
        "effort": EFFORT,
        "codex_cli": subprocess.check_output(["codex", "--version"], text=True).strip(),
        "treatment": "Controlled pre-write repetition of the exact relevant source versus an unrelated source already in the packet.",
        "scope": (
            "The actual model proposes actions in a temporary, tool-free session. Local deterministic code "
            "dispatches them into an isolated Store, then separately advances the shared source."
        ),
        "limits": (
            "Two fixed fixtures per arm. Prompt says the brief will be reused and teaches both actions. "
            "A live reference can be inappropriate for archival or independently authored text. "
            "No production editor integration, hook delivery, or automatic retrieval key discovery."
        ),
        "aggregate": aggregate(rows),
        "trials": rows,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
