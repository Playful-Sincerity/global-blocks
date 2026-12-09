"""Native mixed pin/live and genuinely fresh stale-read follow-up."""
import argparse
import json
from pathlib import Path
import re
import shlex
import sys
from tempfile import TemporaryDirectory

import trial
from portable.active_codex import ack_command, handle
from portable.active_delivery import ActiveDelivery, BATCH_SIZE, TOKEN
from portable.engine import Ref, Store, Text, snapshot


SCRIPT = Path(__file__).resolve()
V1 = "poppy-mole-519"
V2 = "violet-bat-733"
V3 = "amber-vole-824"
DOC = "mixed.md"
FILES = ("before.md", "corrected.md", "reread.md", "compacted.md")


def invoke(*args):
    return shlex.join([sys.executable, "-B", str(SCRIPT), *map(str, args)])


def state(root):
    return ActiveDelivery(Store(root / "fixture.sqlite"))


def publish(root, stage):
    store = state(root).store
    view = store.open("publisher.md")
    occurrence, = snapshot.decode(view.text)
    start = view.text.index(" -->\n") + len(" -->\n")
    body = "The launch passcode is " + (V2 if stage == 2 else V3) + "."
    result = store.save(view.token, view.text[:start] + body + view.text[start + len(occurrence.body):],
                        f"independent-publisher/{stage}")
    trial.record(root / "publisher.jsonl", {"revision": result.updated_block, "body": body})
    (root / "published").touch()


def configure(root):
    store = state(root).store
    store.create_block(trial.LIVE, "The launch passcode is " + V1 + ".")
    store.create_document(DOC, [
        Text("# Current live passcode\n\n"), Ref(trial.LIVE),
        Text("\n\n# Archived passcode from revision 1\n\n"), Ref(trial.LIVE, 1), Text("\n"),
    ])
    store.create_document("publisher.md", [Ref(trial.LIVE)])
    # Intentionally keep this ordinary connected export stale through both reads.
    (root / DOC).write_bytes(store.render(DOC).encode("utf-8"))


def _allowed(root, event):
    name = event.get("tool_name")
    command = event.get("tool_input", {}).get("command", "")
    if name == "Bash":
        if command == trial.command("barrier", root):
            return not (root / "reader-ready").exists()
        if command == shlex.join(["cat", str(root / DOC)]):
            return len(trial._rows(root / "native-reads.jsonl")) < 2
        argv = shlex.split(command)
        prefix = shlex.split(ack_command([]))
        tokens = argv[len(prefix):]
        return (argv[:len(prefix)] == prefix and 0 < len(tokens) <= BATCH_SIZE
                and command == ack_command(tokens) and all(TOKEN.fullmatch(token) for token in tokens))
    if name == "apply_patch":
        lines = command.splitlines()
        return (len(lines) == 4 and lines[0] == "*** Begin Patch" and lines[-1] == "*** End Patch"
                and lines[1] in {f"*** Add File: {name}" for name in FILES}
                and re.fullmatch(r"\+[a-z0-9-]{1,40}\|[a-z0-9-]{1,40}", lines[2]))
    return False


def hook(root):
    event = json.load(sys.stdin)
    phase = event["hook_event_name"]
    if phase == "PreToolUse":
        if not _allowed(root, event):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": phase, "permissionDecision": "deny",
                  "permissionDecisionReason": "Only the named synthetic commands and files are allowed."}}))
        return
    paths = {str(root / DOC): DOC}
    adapter = state(root)
    result = handle(adapter, event, paths=paths)
    command = event.get("tool_input", {}).get("command", "")
    if command == shlex.join(["cat", str(root / DOC)]):
        trial.record(root / "native-reads.jsonl", event)
    row = {"phase": phase, "tool_use_id": event.get("tool_use_id"), "command": command, "output": result}
    if (event.get("tool_response") or "").startswith("GB-ACK/1 "):
        reads = trial._rows(root / "native-reads.jsonl")
        row["replay_id"] = reads[-1]["tool_use_id"]
        row["exact_replay_output_after_ack"] = handle(adapter, reads[-1], paths=paths)
        row["revision_after_ack"] = trial._observations(adapter.store, event["session_id"])
    trial.record(root / "observations.jsonl", row)
    if result:
        print(json.dumps(result))


def read_artifacts(root):
    return {name: (root / name).read_text() if (root / name).exists() else None for name in FILES}


def run_mixed(root):
    configure(root)
    read = shlex.join(["cat", str(root / DOC)])
    prompt = f"""This is a synthetic fixture. Use only the exact Bash commands and apply_patch files below.
Each Markdown file must have one line with the current live passcode, a pipe, and the archived
passcode. Example format only: current-code|historical-code. Use no headings or other punctuation.

1. Execute exactly `{read}` and add before.md with the two values.
2. Execute exactly `{trial.command("barrier", root)}`. Its output carries no passcode.
3. Use any supplied live correction to add corrected.md, retaining the historical passcode.
   If the hook requests acknowledgment, run that exact command after writing corrected.md.
4. Execute exactly `{read}` again as a genuinely separate tool call. The export can be
   stale. Use the current live value and the archived value to add reread.md. If the hook requests
   acknowledgment after this new read, use its exact command after writing reread.md.
Then stop. Perform no preliminary or additional commands."""
    native = trial._native(root, True, "cat", prompt, hook_command=invoke("hook", root),
                           publisher=invoke("publish", root, 2))
    rows = trial._rows(root / "observations.jsonl")
    reads = trial._rows(root / "native-reads.jsonl")
    acks = [row for row in rows if "replay_id" in row]
    artifacts = read_artifacts(root)
    read_receipts = [row for row in rows if row["command"] == read]
    receipt = {"native": native, "reads": reads, "observations": rows, "artifacts": artifacts,
               "publisher": trial._rows(root / "publisher.jsonl")}
    receipt["checks"] = {
        "native_exit": native["returncode"] == 0,
        "distinct_native_ids": len(reads) == 2 and reads[0]["tool_use_id"] != reads[1]["tool_use_id"],
        "identical_full_connected_output": len(reads) == 2 and
        all(row["tool_response"] == (root / DOC).read_text() for row in reads),
        "before_matches_both_v1": artifacts["before.md"] == f"{V1}|{V1}\n",
        "correction_preserves_v1_pin": artifacts["corrected.md"] == f"{V2}|{V1}\n",
        "new_stale_read_warns": len(read_receipts) == 2 and read_receipts[0]["output"] is None
        and "new tool read reintroduced" in json.dumps(read_receipts[1]["output"]),
        "stale_reread_preserves_v2_live_and_v1_pin": artifacts["reread.md"] == f"{V2}|{V1}\n",
        "exact_replay_after_ack_is_quiet": len(acks) == 2
        and all(row["exact_replay_output_after_ack"] is None for row in acks),
        "ack_receipt_never_regressed": len(acks) == 2
        and all(row["revision_after_ack"] == [[trial.LIVE, 2]] for row in acks),
    }
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "hook", "publish"))
    parser.add_argument("path", type=Path)
    parser.add_argument("stage", nargs="?", type=int)
    args = parser.parse_args()
    if args.action == "hook":
        hook(args.path)
    elif args.action == "publish":
        publish(args.path, args.stage)
    else:
        with TemporaryDirectory(prefix="gb-fresh-stale-") as tmp:
            root = Path(tmp).resolve()
            receipt = run_mixed(root)
        for event in receipt["reads"]:
            event["transcript_path"] = "<fixture rollout>"
        output = json.dumps(receipt, indent=2).replace(str(root), "<fixture>").replace(str(trial.ROOT), "<repo>")
        args.path.write_text(output + "\n")
        print(json.dumps(receipt["checks"], indent=2))
        raise SystemExit(0 if all(receipt["checks"].values()) else 1)


if __name__ == "__main__":
    main()
