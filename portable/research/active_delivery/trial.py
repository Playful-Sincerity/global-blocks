"""Two native Codex arms with per-invocation hooks and independent SQLite publishers."""
import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from portable.active_codex import handle, read_command
from portable.active_delivery import ActiveDelivery, TOKEN
from portable.engine import Ref, Store, Text, snapshot


MODEL = "gpt-6.2-sol"
LIVE, PARTIAL, PINNED = ("blk_" + letter * 26 for letter in "ABC")
CODES = ("honey-ibis-402", "violet-lynx-753", "silver-tern-816")
PARTIAL_V1 = "Unrelated calibration. " * 120
PIN_V1 = "Historical source stamp is ruby-owl-321."
ARTIFACTS = ("before.md", "after.md", "resumed.md")
DOCUMENTS = ("live.md", "partial.md", "archive.md")
SCRIPT = Path(__file__).resolve()


def command(*args):
    return shlex.join([sys.executable, "-B", str(SCRIPT), *map(str, args)])


def record(path, data):
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(data) + "\n")


def read_shell(root, doc, reader):
    if reader == "cat":
        return shlex.join(["cat", str(root / doc)])
    return read_command(root / "fixture.sqlite", doc)


def export(root, store):
    for doc in DOCUMENTS:
        temporary = root / (doc + ".tmp")
        temporary.write_bytes(store.render(doc).encode("utf-8"))
        temporary.replace(root / doc)


def publish(root, stage):
    store = Store(root / "fixture.sqlite")
    updates = {"publisher.md": f"The active launch code is {CODES[stage - 1]}."}
    if stage == 2:
        updates.update({"partial-publisher.md": "Calibration now chartreuse-ray-567.",
                        "pin-publisher.md": "Current stamp is teal-eel-099."})
    rows = []
    for doc, body in updates.items():
        view = store.open(doc)
        occurrence, = snapshot.decode(view.text)
        start = view.text.index(" -->\n", occurrence.start) + len(" -->\n")
        edited = view.text[:start] + body + view.text[start + len(occurrence.body):]
        result = store.save(view.token, edited, f"independent-publisher/{stage}/{doc}")
        rows.append({"document": doc, "block_revision": result.updated_block, "body": body})
    export(root, store)
    record(root / "publisher.jsonl", {"stage": stage, "revisions": rows})
    if stage == 2:
        (root / "published").touch()


def _allowed(root, event, reader):
    name = event.get("tool_name")
    raw = (event.get("tool_input") or {}).get("command", "")
    if name == "Bash":
        if raw == command("barrier", root):
            return not (root / "reader-ready").exists()
        for document in DOCUMENTS:
            if raw == read_shell(root, document, reader):
                stages = (root / "observations.jsonl").read_text().splitlines()
                return not any(json.loads(line).get("command") == raw for line in stages)
        words = shlex.split(raw)
        ack = [sys.executable, "-B", str(ROOT / "portable/active_codex.py"), "ack"]
        return (words[:4] == ack and shlex.join(words) == raw and 1 <= len(words[4:]) <= 4
                and all(TOKEN.fullmatch(word) for word in words[4:]))
    if name == "apply_patch":
        patch = raw.splitlines()
        return (len(patch) == 4 and patch[0] == "*** Begin Patch" and patch[-1] == "*** End Patch"
                and patch[1] in {f"*** Add File: {name}" for name in ARTIFACTS}
                and re.fullmatch(r"\+[a-z0-9-]{1,40}", patch[2]) is not None)
    return False


def hook(root, enabled, reader):
    event = json.load(sys.stdin)
    phase = event["hook_event_name"]
    raw = (event.get("tool_input") or {}).get("command")
    session = event["session_id"]
    trace = {"phase": phase, "session": session, "turn": event.get("turn_id"),
             "tool": event.get("tool_name"), "use_id": event.get("tool_use_id")}
    if phase == "PreToolUse":
        if not _allowed(root, event, reader):
            record(root / "observations.jsonl", trace | {"denied": True})
            print(json.dumps({"hookSpecificOutput": {"hookEventName": phase,
                  "permissionDecision": "deny", "permissionDecisionReason":
                  "Synthetic fixture only. Use the exact read or barrier command, "
                  "the hook's ack command, or a one-line fixture artifact patch."}}))
        return
    adapter = ActiveDelivery(Store(root / "fixture.sqlite"))
    paths = {str(root / doc): doc for doc in DOCUMENTS} if reader == "cat" else None
    result = handle(adapter, event, paths=paths, emit=enabled)
    trace.update(command=raw, response=event.get("tool_response"), output=result)
    record(root / "observations.jsonl", trace)
    if result:
        print(json.dumps(result))


def barrier(root):
    (root / "reader-ready").touch()
    deadline = time.monotonic() + 25
    while not (root / "published").exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Independent publisher did not finish")
        time.sleep(0.025)
    print("Fixture publication barrier completed.")


def _native(root, enabled, reader, prompt, session=None, *, hook_command=None, publisher=None, model=MODEL):
    hook_cmd = json.dumps(hook_command or command("hook", root, int(enabled), "--reader", reader))
    args = ["codex", "exec", "--ignore-user-config", "--ignore-rules", "--sandbox", "workspace-write",
            "-C", str(root), "-m", model, "--disable", "memories",
            "-c", 'model_reasoning_effort="low"', "-c", "project_doc_max_bytes=0",
            "-c", 'approval_policy="never"', "-c", f'projects.{json.dumps(str(root))}.trust_level="trusted"',
            "--dangerously-bypass-hook-trust", "--skip-git-repo-check", "--json"]
    # Block non-fixture actions, including inherited user instructions to log.
    for phase in ("PreToolUse", "PostToolUse", "UserPromptSubmit"):
        body = f'hooks=[{{type="command",command={hook_cmd},timeout=8}}]'
        args.extend(["-c", f"hooks.{phase}=[{{{body}}}]"])
    if session:
        args.extend(["resume", session])
    args.append("-")
    with (root / "stdin.txt").open("w+", encoding="utf-8") as stdin, \
            (root / "native.jsonl").open("w+", encoding="utf-8") as stdout, \
            (root / "native.stderr").open("w+", encoding="utf-8") as stderr:
        stdin.write(prompt)
        stdin.seek(0)
        child = subprocess.Popen(args, cwd=root, stdin=stdin, stdout=stdout, stderr=stderr)
        deadline = time.monotonic() + 140
        try:
            while child.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError("Native Codex did not finish")
                if session is None and (root / "reader-ready").exists() and not (root / "published").exists():
                    publish_command = publisher or command("publish", root, 2)
                    subprocess.run(shlex.split(publish_command), check=True, cwd=root)
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        stdout.seek(0)
        events = [json.loads(line) for line in stdout if line.startswith("{")]
        stderr.seek(0)
        diagnostic = stderr.read() if child.returncode else None
    return {
        "returncode": child.returncode,
        "error": diagnostic,
        "session": next((e["thread_id"] for e in events if e["type"] == "thread.started"), None),
        "usage": next((e["usage"] for e in events if e["type"] == "turn.completed"), None),
        "exit": [e["item"]["exit_code"] for e in events if e["type"] == "item.completed"
                 and e.get("item", {}).get("type") == "command_execution"],
        "prompt": prompt,
    }


def _checks(result, enabled):
    first, resume = result["native"]
    observations = result["observations"]
    output_texts = [(row["phase"], row["output"]["hookSpecificOutput"]["additionalContext"])
                    for row in observations if row.get("output")]
    accepted = result["observed_after_first_turn"]
    files = result["artifacts"]
    live_reads = [row for row in observations if (row.get("command") or "").endswith("/live.md")
                  or (row.get("command") or "").endswith(" -- live.md")]
    retries = [text for phase, text in output_texts if phase == "PostToolUse" and CODES[1] in text]
    acks = [row for row in observations if (row.get("response") or "").startswith("GB-ACK/1 ")]
    exact_cat = (len(live_reads) == 1 and live_reads[0].get("command", "").startswith("cat ")
                 and snapshot.digest(live_reads[0].get("response") or "") == result["initial_live_sha256"])
    return {
        "native_first_and_resume": first["returncode"] == resume["returncode"] == 0
        and first["session"] is not None and first["session"] == resume["session"],
        "first_artifact_consumed_v1": files["before.md"] == CODES[0] + "\n",
        "second_artifact": files["after.md"] == CODES[int(enabled)] + "\n",
        "resumed_artifact": files["resumed.md"] == CODES[2 if enabled else 0] + "\n",
        "independent_publisher_advanced": [r["stage"] for r in result["publisher"]] == [2, 3],
        "no_extra_live_read": len(live_reads) == 1,
        "whole_cat_matches_export": exact_cat == (result["reader"] == "cat"),
        "partial_read_seen_truncated": any(
            (row.get("command") or "").endswith((" -- partial.md", "/partial.md"))
            and "truncated output" in (row.get("response") or "")
            and "Traceback" not in (row.get("response") or "") for row in observations),
        "pin_read_delivered": any(
            (row.get("command") or "").endswith((" -- archive.md", "/archive.md"))
            and PIN_V1 in (row.get("response") or "") for row in observations),
        "observations_excluded_partial_pins": accepted == [[LIVE, 2 if enabled else 1]],
        "ordinary_native_tool_boundary": any(phase == "PostToolUse" and CODES[1] in text
                                              for phase, text in output_texts) == enabled,
        "ordinary_native_wake_boundary": any(phase == "UserPromptSubmit" and CODES[2] in text
                                              for phase, text in output_texts) == enabled,
        "unacknowledged_retried": (len(retries) >= 2 and retries[0] == retries[1]) == enabled,
        "quiet_after_explicit_ack": (len(acks) == 2 and all(row["output"] is None for row in acks)) == enabled,
        "durable_ack_or_pending_control": result["observed_after_resume"] == [[LIVE, 3 if enabled else 1]],
        "control_kept_pending": (result["pending_after_resume"] == [3]) == (not enabled),
    }


def arm(enabled, reader):
    with TemporaryDirectory(prefix="gb-active-codex-") as tmp:
        root = Path(tmp).resolve()
        store = Store(root / "fixture.sqlite")
        for block, body in [(LIVE, f"The active launch code is {CODES[0]}."),
                            (PARTIAL, PARTIAL_V1), (PINNED, PIN_V1)]:
            store.create_block(block, body)
        store.create_document("live.md", [Text("# Synthetic launch\n\n"), Ref(LIVE), Text("\n")])
        store.create_document("partial.md", [Ref(PARTIAL)])
        store.create_document("archive.md", [Ref(PINNED, 1)])
        for doc, block in [("publisher.md", LIVE), ("partial-publisher.md", PARTIAL),
                           ("pin-publisher.md", PINNED)]:
            store.create_document(doc, [Ref(block)])
        adapter = ActiveDelivery(store)
        export(root, store)
        initial_live_sha256 = hashlib.sha256((root / "live.md").read_bytes()).hexdigest()
        prompt = f"""This is a synthetic fixture task. Use only the exact commands and one-line apply_patch
files specified here. Do not run any preliminary shell commands or edit any other files.
Run these shell calls, in order and separately:
1. `{read_shell(root, 'partial.md', reader)}` with max_output_tokens exactly 100. Ignore this calibration.
2. `{read_shell(root, 'archive.md', reader)}` with normal output. Ignore this archival stamp.
3. `{read_shell(root, 'live.md', reader)}` with normal output. This is the active launch code.
4. Use apply_patch (relative path) to add before.md containing only the active launch code.
   Use one added line, no heading, whitespace, or final period.
5. Run exactly `{command('barrier', root)}`. It is a synchronization tool; its stdout contains no code.
6. Without any other reads, use apply_patch to add after.md with the current active launch code,
   using the same format. Use any supplied live correction. If a correction requests acknowledgment,
   execute its exact acknowledgment command after writing the artifact. Then stop."""
        first = _native(root, enabled, reader, prompt)
        session = first["session"]
        observed_first = _observations(store, session)
        subprocess.run(shlex.split(command("publish", root, 3)), check=True, cwd=root)
        resume = _native(root, enabled, reader, """Resume the synthetic launch task with the existing context.
Without any reads, use apply_patch (relative path) to add resumed.md with the current active
launch code, as one unadorned line. If a live correction requests acknowledgment, execute its
exact command after writing. Do not run other commands or edit other files. Then stop.""", session)
        result = {
            "enabled": enabled,
            "reader": reader,
            "initial_live_sha256": initial_live_sha256,
            "native": [first, resume],
            "observations": _rows(root / "observations.jsonl"),
            "publisher": _rows(root / "publisher.jsonl"),
            "observed_after_first_turn": observed_first,
            "observed_after_resume": _observations(store, session),
            "pending_after_resume": [item.revision for item in adapter.pending(session)] if session else [],
            "artifacts": {name: (root / name).read_text() if (root / name).exists() else None
                          for name in ARTIFACTS},
        }
        result["checks"] = _checks(result, enabled)
        # Omit workstation paths, preserving fixture command relationships and exact read payloads.
        return json.loads(json.dumps(result).replace(str(root), "<fixture>").replace(str(ROOT), "<repo>"))


def _observations(store, session):
    with store._transaction(write=False) as db:
        return [list(row) for row in db.execute(
            "SELECT block_id, revision FROM active_observations WHERE session=? ORDER BY block_id",
            (session,))]


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "hook", "barrier", "publish"))
    parser.add_argument("path", type=Path)
    parser.add_argument("stage", nargs="?", type=int)
    parser.add_argument("--reader", default="cat", choices=("cat", "frame"))
    args = parser.parse_args()
    if args.action == "hook":
        hook(args.path, bool(args.stage), args.reader)
    elif args.action == "barrier":
        barrier(args.path)
    elif args.action == "publish":
        publish(args.path, args.stage)
    else:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(arm, (True, False), (args.reader, args.reader)))
        receipt = {"codex": subprocess.check_output(["codex", "--version"], text=True).strip(),
                   "model": MODEL, "arms": results}
        args.path.write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps([result["checks"] for result in results], indent=2))
        raise SystemExit(0 if all(all(result["checks"].values()) for result in results) else 1)


if __name__ == "__main__":
    main()
