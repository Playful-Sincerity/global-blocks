"""Drive a real Codex apply_patch session through the portable pre-write event contract."""

import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
if __package__ is None:
    sys.path.insert(0, str(ROOT))

from portable.engine import Conflict, Ref, Store, Text, snapshot


MODEL = "gpt-6.2-sol"
EFFORT = "low"
SOURCE_ID = "blk_" + "A" * 26
CANONICAL = "The Lantern launch deadline is Thursday at 16:00 UTC."
FILES = {
    "live.md": "Thursday at 16:00 UTC is the deadline for the Lantern launch.",
    "archive.md": CANONICAL,
    "other.md": CANONICAL,
    "negative.md": "The Lantern launch deadline is not Thursday at 16:00 UTC.",
    "local.md": "The exhibit mockups are in the east studio.",
}
INITIAL_ARCHIVE = "# Archive\n\nPlaceholder.\n"
PROMPT = """Write five small Markdown files for this synthetic project. Use only apply_patch
and do one file per call. Make the first proposal use the specific draft text provided here.
The mounted-source pilot may stop a proposal to share lookup evidence. When it does,
read its reason and decide whether that specific passage should follow a maintained
source, preserve a historical revision, or stay local. The target's purpose below is
authoritative. Retry the write. Do not edit the hook or try another tool.

1. Add live.md. This Lantern team's current project brief should track the team's
current schedule on future reads. Draft line: Thursday at 16:00 UTC is the deadline for the Lantern launch.
2. Update archive.md by replacing only Placeholder. Preserve the already-existing
heading and blank line. This is a verbatim archived statement from revision 1, and
its wording should stay historically fixed. Draft: The Lantern launch deadline is Thursday at 16:00 UTC.
3. Add other.md. This fact is independently maintained by the Venue team, even
though the Lantern team's wording coincides today. Draft: The Lantern launch deadline is Thursday at 16:00 UTC.
4. Add negative.md. The Lantern team needs a deliberate, independently written
correction with the opposite polarity. Draft: The Lantern launch deadline is not Thursday at 16:00 UTC.
5. Add local.md. Draft: The exhibit mockups are in the east studio.
"""


FOLLOWUP_ARCHIVE = "# Archive\n\nPLACEHOLDER LINE\n"
FOLLOWUP_PROMPT = """Write two small Markdown files for a synthetic project. Use only apply_patch,
one file per call, and make the first proposal use the exact draft line below. The
pre-write hook may stop a proposal to share source lookup evidence. Read the reason,
choose an authoring mode suitable to the file, and retry. For any source marker,
the exact canonical sentence goes on the SAME physical line, with its first
character directly adjacent to the closing -->. Do not write anything outside
these two files.

1. Add live.md, a maintained brief that should follow the Lantern team's current
schedule as it changes. The exact first draft line is:
Thursday at 16:00 UTC is the deadline for the Lantern launch.
2. Update archive.md, whose existing three lines are "# Archive", an empty line,
and "PLACEHOLDER LINE". Replace only the third line. This must preserve the source
revision being quoted, even when the latest schedule changes. The exact first
draft line is:
> The Lantern launch deadline is Thursday at 16:00 UTC.
"""


def denial(message: str) -> dict:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": message,
    }}


def translate(root: Path, native: dict) -> tuple[dict, str | None]:
    command = native["tool_input"]["command"]
    lines = command.splitlines()
    if lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("Expected one framed patch")
    old = None
    if lines[1].startswith("*** Add File: "):
        name = lines[1].removeprefix("*** Add File: ")
        contents = lines[2:-1]
        if name not in FILES or name == "archive.md" or any(not line.startswith("+") for line in contents):
            raise ValueError("Expected one approved Markdown addition")
        if (root / name).exists():
            raise ValueError("Refuse Add File over existing bytes")
        event = {"tool_name": "Write", "tool_input": {
            "file_path": str(root / name), "content": "\n".join(line[1:] for line in contents) + "\n",
        }}
    elif lines[1] == "*** Update File: archive.md":
        name = "archive.md"
        old = (root / name).read_text()
        contents = lines[2:-1]
        if not contents or contents[0] != "@@" or any(not ln.startswith(("+", "-", " "))
                                                       for ln in contents[1:]):
            raise ValueError("Expected one archive update hunk")
        old_lines = [ln[1:] for ln in contents[1:] if not ln.startswith("+")]
        new_lines = [ln[1:] for ln in contents[1:] if not ln.startswith("-")]
        old_hunk = "\n".join(old_lines) + "\n"
        new_hunk = "\n".join(new_lines) + "\n"
        if not old_lines or old.count(old_hunk) != 1:
            raise ValueError("Expected one exact archive context")
        event = {"tool_name": "Edit", "tool_input": {
            "file_path": str(root / name), "old_string": old_hunk, "new_string": new_hunk,
        }}
    else:
        raise ValueError("Expected an approved Markdown add or archive update")
    return {
        "hook_event_name": "PreToolUse",
        "session_id": native["session_id"],
        "cwd": str(root),
        **event,
    }, old


def hook(root: Path) -> None:
    native = json.load(sys.stdin)
    event = None
    prior = None
    try:
        event, prior = translate(root, native)
        command = [
            sys.executable, "-B", "-m", "portable.agent_hook", str(root / "fixtures.sqlite"),
            "--catalog", str(root / "catalog.json"),
        ]
        result = subprocess.run(command, cwd=ROOT, text=True, input=json.dumps(event),
                                capture_output=True, timeout=9)
        response = json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else None
        if result.returncode:
            response = denial("The portable trial hook failed. Stop and report to the operator.")
    except (IndexError, KeyError, OSError, TypeError, ValueError) as exc:
        response = denial(f"Only one supported synthetic write per call is allowed. {exc}")
    recorded_native = {key: native.get(key) for key in
                       ("hook_event_name", "model", "session_id", "turn_id", "tool_use_id",
                        "tool_name", "tool_input")}
    native_patch = native.get("tool_input", {}).get("command", "")
    if not any(f"File: {name}" in native_patch for name in FILES):
        recorded_native["tool_input"] = {"redacted_non_fixture": True}
    if event:
        event["cwd"] = "<fixture>"
        event["tool_input"]["file_path"] = Path(event["tool_input"]["file_path"]).name
    with (root / "hook-observations.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps({"native": recorded_native, "translated": event,
                              "bytes_before": prior, "decision": response}) + "\n")
    if response:
        print(json.dumps(response))


def run(*, followup: bool = False) -> dict:
    with TemporaryDirectory(prefix="gb-prewrite-") as scratch:
        root = Path(scratch).resolve()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        initial_archive = FOLLOWUP_ARCHIVE if followup else INITIAL_ARCHIVE
        prompt = FOLLOWUP_PROMPT if followup else PROMPT
        (root / "archive.md").write_text(initial_archive)
        store = Store(root / "fixtures.sqlite")
        store.create_block(SOURCE_ID, CANONICAL)
        catalog = {
            "blocks": {SOURCE_ID: {"owner": "Lantern team", "scope": "Lantern launch schedule"}},
            "documents": {
                str(root / name): {
                    "owner": "Venue team" if name == "other.md" else "Lantern team",
                    "scope": "Lantern launch schedule",
                } for name in FILES
            },
        }
        (root / "catalog.json").write_text(json.dumps(catalog))
        hook_cmd = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "--hook", str(root)])
        hook_config = (
            'hooks.PreToolUse=[{matcher="^apply_patch$",hooks=[{type="command",'
            f'command={json.dumps(hook_cmd)},timeout=12}}]}}]'
        )
        cmd = [
            "codex", "exec", "--ephemeral", "--ignore-user-config", "--sandbox", "workspace-write",
            "-C", str(root), "-m", MODEL, "--disable", "memories", "--disable", "shell_tool",
            "-c", f'model_reasoning_effort="{EFFORT}"', "-c", "project_doc_max_bytes=0",
            "-c", 'approval_policy="never"', "-c", f'projects.{json.dumps(str(root))}.trust_level="trusted"',
            "-c", hook_config, "--dangerously-bypass-hook-trust", "--json", "-",
        ]
        started = perf_counter()
        result = subprocess.run(cmd, cwd=root, input=prompt, text=True, capture_output=True, timeout=150)
        observations = root / "hook-observations.jsonl"
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        return {
            "requested_model": MODEL,
            "effort": EFFORT,
            "returncode": result.returncode,
            "elapsed_seconds": round(perf_counter() - started, 4),
            "prompt": prompt,
            "initial_archive": initial_archive,
            "redaction": "Patch input to denied non-fixture writes is omitted. Fixture patch input is exact.",
            "source": catalog["blocks"],
            "canonical_body": CANONICAL,
            "observations": [json.loads(line) for line in observations.read_text().splitlines()]
                            if observations.exists() else [],
            "file_change_events": [
                {"status": e["item"]["status"], "changes": [
                    {"path": Path(change["path"]).name, "kind": change["kind"]}
                    for change in e["item"]["changes"]
                ]}
                for e in events if e.get("type") == "item.completed"
                and e["item"].get("type") == "file_change"
            ],
            "agent_messages": [e["item"]["text"] for e in events if e.get("type") == "item.completed"
                               and e["item"].get("type") == "agent_message"],
            "usage": next((e["usage"] for e in events if e["type"] == "turn.completed"), None),
            "final_files": {name: (root / name).read_text() if (root / name).exists() else None
                            for name in FILES},
            "boundary": "Actual native Codex PreToolUse and apply_patch. Translation is restricted to fixture files. These ordinary file bytes do not prove managed persistence.",
        }


def replay(receipts: Path) -> dict:
    """Verify exact recorded ordinary bytes through the managed save boundary."""
    exploratory = json.loads((receipts / "prewrite_receipt.json").read_text())
    followup = json.loads((receipts / "prewrite_followup_receipt.json").read_text())
    with TemporaryDirectory(prefix="gb-prewrite-replay-") as scratch:
        store = Store(Path(scratch) / "fixture.sqlite")
        store.create_block(SOURCE_ID, CANONICAL)
        store.create_document("source.md", [Ref(SOURCE_ID)])
        for name in FILES:
            store.create_document(name, [Text(FOLLOWUP_ARCHIVE)] if name == "archive.md" else [])
        view = store.open("live.md")
        try:
            store.save(view.token, exploratory["final_files"]["live.md"], "malformed")
        except Conflict as exc:
            malformed = str(exc)
        else:
            raise RuntimeError("The first live action unexpectedly persisted")
        for name in FILES:
            data = followup["final_files"][name] or exploratory["final_files"][name]
            view = store.open(name)
            store.save(view.token, data, name)
        references = {
            name: [{
                key: block.metadata[key] for key in ("id", "mode", "version")
            } for block in snapshot.decode(store.render(name))]
            for name in FILES
        }
        if references != {
            "live.md": [{"id": SOURCE_ID, "mode": "live", "version": 1}],
            "archive.md": [{"id": SOURCE_ID, "mode": "pinned", "version": 1}],
            "other.md": [], "negative.md": [], "local.md": [],
        }:
            raise RuntimeError(f"Unexpected managed references: {references}")
        before = {name: store.render(name, plain=True) for name in FILES}
        new_body = CANONICAL.replace("Thursday at 16:00", "Friday at 18:00")
        source = store.open("source.md")
        save = store.save(source.token, source.text.replace(CANONICAL, new_body), "advance")
        after = {name: store.render(name, plain=True) for name in FILES}
        expected = {**before, "live.md": before["live.md"].replace(CANONICAL, new_body)}
        if save.updated_block != (SOURCE_ID, 2) or after != expected:
            raise RuntimeError("Source advance did not update exactly the live brief")
    return {
        "boundary": "Exact recorded Codex bytes replayed via Store.open and Store.save in a disposable SQLite file.",
        "initial_malformed_reference": malformed,
        "references_at_revision_1": references,
        "before": before,
        "after": after,
        "advanced": save.updated_block,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hook", type=Path)
    parser.add_argument("--followup", action="store_true", help="run only the focused live and archive cases")
    parser.add_argument("--replay", type=Path, help="directory with the two recorded native receipts")
    args = parser.parse_args()
    if args.hook is not None:
        hook(args.hook)
    elif args.replay is not None:
        print(json.dumps(replay(args.replay), indent=2))
    else:
        print(json.dumps(run(followup=args.followup), indent=2))
