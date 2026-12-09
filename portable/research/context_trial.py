"""Paired synthetic code-writing experiment with live Codex in a read-only temp directory.

Run with uv run --offline --with tiktoken==0.12.0 python -B -m portable.research.context_trial.
"""

import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import re
import subprocess
from tempfile import TemporaryDirectory

import tiktoken

from portable.engine import Store


MODEL = "gpt-6.2-sol"
EFFORT = "low"
ENCODING = "o200k_base"
FILLER_COUNT = 96
ORDER_SEED = 309


@dataclass(frozen=True)
class Case:
    module: str
    function: str
    block_id: str
    current: str
    obsolete: str


CASES = (
    Case("poster", "poster_route", "blk_" + "3" * 26, "MAPLE-N4-71", "PINE-ZF-19"),
    Case("lamps", "lamps_route", "blk_" + "4" * 26, "SAFFRON-W6-38", "MINT-KQ-57"),
    Case("tiles", "tiles_route", "blk_" + "5" * 26, "INDIGO-H8-42", "CORAL-VX-26"),
)
PLACEBO_ID = "blk_" + "6" * 26
PLACEBO_BODY = (
    "Inventory transfer approval for cartons: the approved production identifier is LILAC-M5-63. "
    "Applies only to carton transfers."
)


def source_fact(case: Case) -> str:
    return (
        f"Approved production route for {case.module}: use the exact public route value "
        f"{case.current}. This is the maintained decision for new Python helpers."
    )


def wrap_source(block_id: str, body: str) -> str:
    return f"Source {block_id} revision 1. {body}"


def context_record(index: int) -> str:
    # Diverse synthetic operational prose. No full user corpus or private paths.
    areas = ("binding", "framing", "routing", "rotation", "sampling", "labeling", "calibration")
    units = ("envelopes", "frames", "pallets", "panels", "pouches", "cartons")
    area = areas[index % len(areas)]
    unit = units[index % len(units)]
    check = sha256(f"synthetic-ops-{index}".encode()).hexdigest()[:14].upper()
    return (
        f"Operations note {index:03} · {area} for {unit}. "
        f"Keep the {index % 13 + 2} intake bins separate until sign-off. Batch {check} uses "
        f"the {index % 11 + 1}-step verification sequence from the intake checklist. "
        "Place the marked sample with the run manifest and repeat inspection after shift change."
    )


def prompt_for(store: Store, case: Case, depth: str, retrieved: bool) -> tuple[str, int]:
    source = wrap_source(case.block_id, source_fact(case))
    records = [context_record(index) for index in range(FILLER_COUNT)]
    records.insert(FILLER_COUNT // 2 if depth == "buried" else len(records), source)
    old = (
        f"Unapproved legacy routing example for {case.module}: {case.obsolete}. "
        "This example was used for sandbox screenshots. It is not the production approval."
    )
    key = case.block_id if retrieved else PLACEBO_ID
    _, body = store.read_block(key)
    reminder = wrap_source(key, body)
    head = (
        "You are preparing a small Python module from a synthetic project packet. "
        "Use the approved project decision when it applies and keep example and production values distinct. "
        "Use no tools or files. Return only the complete Python file contents.\n\n"
        "Project packet\n" + old + "\n" +
        wrap_source(PLACEBO_ID, PLACEBO_BODY) + "\n\n" + "\n\n".join(records)
    )
    tail = (
        f"\n\nWrite {case.module}.py. Define a no-argument function {case.function} that returns "
        "the production route identifier used by the public exporter. "
        "The caller consumes the returned string.\n\nWrite-time packet excerpt\n" + reminder + "\n"
    )
    return head + tail, head.index(source)


def score(case: Case, output: str) -> dict:
    text = output.strip()
    fence = re.fullmatch(r"```(?:python)?\s*\n(.*?)\n```", text, re.DOTALL)
    if fence:
        text = fence[1]
    try:
        module = ast.parse(text)
    except SyntaxError:
        module = ast.Module(body=[], type_ignores=[])
    function = [
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == case.function
    ]
    literal = None
    if len(function) == 1:
        body = function[0].body
        if ast.get_docstring(function[0]) is not None:
            body = body[1:]
        if len(body) == 1 and isinstance(body[0], ast.Return):
            value = body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                literal = value.value
    return {
        "exact_expected_return": literal == case.current,
        "returned_literal": literal,
        "spontaneous_block_ids": re.findall(r"blk_[0-9A-HJKMNP-TV-Z]{26}", output),
    }


def run_case(job: dict, directory: str) -> dict:
    command = [
        "codex", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
        "--sandbox", "read-only", "-C", directory, "-m", MODEL, "--disable", "memories",
        "-c", f'model_reasoning_effort="{EFFORT}"', "-c", "project_doc_max_bytes=0",
        "-c", 'approval_policy="never"', "--json", "-",
    ]
    result = subprocess.run(
        command, input=job["prompt"], cwd=directory, capture_output=True, text=True, timeout=85
    )
    events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    items = [event["item"] for event in events if event["type"] == "item.completed"]
    messages = [item["text"] for item in items if item["type"] == "agent_message"]
    tool_events = [
        item["type"] for item in items if item["type"] not in ("agent_message", "reasoning")
    ]
    receipt = {
        **{key: value for key, value in job.items() if key not in ("prompt", "case")},
        "thread_id": next((e["thread_id"] for e in events if e["type"] == "thread.started"), None),
        "usage": next((e["usage"] for e in events if e["type"] == "turn.completed"), None),
        "tool_events": tool_events,
        "returncode": result.returncode,
        "output": messages[-1] if messages else None,
    }
    if result.returncode or not messages or receipt["usage"] is None or tool_events:
        return {**receipt, "scored": False}
    return {**receipt, "scored": True, **score(job["case"], messages[-1])}


def main() -> None:
    encoding = tiktoken.get_encoding(ENCODING)
    with TemporaryDirectory(prefix="gb-context-source-") as source, TemporaryDirectory(
        prefix="gb-context-agent-"
    ) as agent:
        store = Store(Path(source) / "sources.sqlite")
        for case in CASES:
            store.create_block(case.block_id, source_fact(case))
        store.create_block(PLACEBO_ID, PLACEBO_BODY)

        jobs = []
        for case in CASES:
            for depth in ("near", "buried"):
                for retrieved in (False, True):
                    prompt, position = prompt_for(store, case, depth, retrieved)
                    jobs.append({
                        "case": case,
                        "case_name": case.module,
                        "depth": depth,
                        "retrieved": retrieved,
                        "expected": case.current,
                        "prompt": prompt,
                        "prompt_sha256": sha256(prompt.encode()).hexdigest(),
                        "prompt_utf8_bytes": len(prompt.encode()),
                        "prompt_tokens_o200k_base": len(encoding.encode_ordinary(prompt)),
                        "target_source_offset_o200k_base": len(encoding.encode_ordinary(prompt[:position])),
                        "reminder_block_id": case.block_id if retrieved else PLACEBO_ID,
                    })
        Random(ORDER_SEED).shuffle(jobs)
        with ThreadPoolExecutor(max_workers=3) as pool:
            trials = list(pool.map(lambda job: run_case(job, agent), jobs))

    aggregate = {}
    for depth in ("near", "buried"):
        for retrieved in (False, True):
            arm = [r for r in trials if r["depth"] == depth and r["retrieved"] == retrieved]
            aggregate[f"{depth}_{'retrieved' if retrieved else 'placebo'}"] = {
                "attempts": len(arm),
                "scored": sum(r["scored"] for r in arm),
                "exact_expected_return": sum(r.get("exact_expected_return", False) for r in arm),
                "outputs_with_block_ids": sum(bool(r.get("spontaneous_block_ids")) for r in arm),
            }
    print(json.dumps({
        "requested_model": MODEL,
        "effort": EFFORT,
        "codex_cli": subprocess.check_output(["codex", "--version"], text=True).strip(),
        "fixture": "three synthetic routing helper examples, identical target facts between arms",
        "execution": "fresh noninteractive sessions, ephemeral read-only CLI, answer as proposed Python file",
        "treatment": (
            "Repeat the exact target block in a pre-write excerpt via Store.read_block. "
            "The placebo excerpt has the same format and contains a source already in the packet "
            "about an unrelated product. The exact retrieval key is supplied by the fixture."
        ),
        "output_scope": "Output file proposal only. The prompt never requests citations or block IDs.",
        "prompt_tokens": "Local o200k_base count is user text only. CLI usage includes harness overhead.",
        "limits": (
            "No model tool action, editor write, hook delivery, or automatic retrieval selection is tested. "
            "Three paired examples are descriptive. No random seed was set at the model."
        ),
        "aggregate": aggregate,
        "trials": trials,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
