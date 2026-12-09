"""Force real Codex app-server compaction and inspect only the synthetic rollout."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from queue import Queue, Empty
import shlex
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic

import adversarial as fixture
import trial


def _relay(stdout, queue):
    for line in stdout:
        queue.put(json.loads(line))
    queue.put(None)


def _contains_text(value, text):
    if isinstance(value, str):
        return text in value
    if isinstance(value, dict):
        return any(_contains_text(item, text) for item in value.values())
    if isinstance(value, list):
        return any(_contains_text(item, text) for item in value)
    return False


def compact(root, session, rollout, delivered):
    before = rollout.stat().st_size
    notifications = []
    with subprocess.Popen(
        ["codex", "app-server", "--disable", "hooks", "--disable", "memories", "--stdio"],
        cwd=root, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        inbox = Queue()
        Thread(target=_relay, args=(process.stdout, inbox), daemon=True).start()

        def send(method, params=None, request_id=None):
            message = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                message["params"] = params
            if request_id is not None:
                message["id"] = request_id
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()

        def wait_for(predicate, timeout=60):
            deadline = monotonic() + timeout
            while monotonic() < deadline:
                try:
                    message = inbox.get(timeout=max(0, deadline - monotonic()))
                except Empty:
                    break
                if message is None:
                    raise RuntimeError("Native app-server exited before compaction completed")
                if message.get("error"):
                    raise RuntimeError(str(message["error"]))
                params = message.get("params", {})
                if message.get("method") in {"turn/started", "turn/completed", "item/started", "item/completed"} \
                        and params.get("threadId") == session:
                    item = params.get("item") or {}
                    turn = params.get("turn") or {}
                    notifications.append({"method": message["method"], "type": item.get("type"),
                                          "status": turn.get("status")})
                if predicate(message):
                    return message
            raise TimeoutError("Native app-server response did not arrive")

        try:
            send("initialize", {"clientInfo": {"name": "gb-compaction-fixture", "version": "1"}}, 1)
            wait_for(lambda m: m.get("id") == 1)
            send("initialized")
            send("thread/resume", {"threadId": session, "cwd": str(root), "excludeTurns": True,
                                   "approvalPolicy": "never", "sandbox": "read-only"}, 2)
            resumed = wait_for(lambda m: m.get("id") == 2)["result"]["thread"]
            if resumed["id"] != session:
                raise RuntimeError("Compaction app-server resumed a different thread")
            send("thread/compact/start", {"threadId": session}, 3)
            wait_for(lambda m: m.get("id") == 3)
            complete = wait_for(lambda m: m.get("method") == "turn/completed"
                                and m.get("params", {}).get("threadId") == session)
            status = complete["params"]["turn"]["status"]
        finally:
            process.terminate()
            process.wait(timeout=10)

    with rollout.open("rb") as file:
        file.seek(before)
        records = [json.loads(row) for row in file if row.strip()]
    compacted = [r["payload"] for r in records if r.get("type") == "compacted"]
    replacement = compacted[-1].get("replacement_history") if compacted else None
    serialized = json.dumps(replacement, ensure_ascii=False, sort_keys=True)
    return {
        "session": session,
        "turn_status": status,
        "native_notifications": notifications,
        "rollout_compacted_count": len(compacted),
        "replacement_count": len(replacement) if isinstance(replacement, list) else None,
        "replacement_item_types": [item.get("type") for item in replacement] if replacement else [],
        "replacement_sha256": sha256(serialized.encode()).hexdigest(),
        "old_raw_tool_output_in_replacement": _contains_text(replacement, delivered.strip()),
        "old_code_visible_in_replacement": fixture.V1 in serialized,
        "any_old_occurrence_token_visible_in_replacement": any(
            occurrence.metadata["token"] in serialized for occurrence in trial.snapshot.decode(delivered)),
    }


def run(root):
    fixture.configure(root)
    read = shlex.join(["cat", str(root / fixture.DOC)])
    hook = fixture.invoke("hook", root)
    native = trial._native(root, True, "cat", f"""This is an isolated synthetic task.
Execute exactly `{read}` once. Then use apply_patch to add before.md with the
current live passcode, a pipe, and its archived passcode as the only line.
Perform no other commands or edits.""", hook_command=hook)
    event, = trial._rows(root / "native-reads.jsonl")
    boundary = compact(root, native["session"], Path(event["transcript_path"]), event["tool_response"])
    receipt_before_publish = trial._observations(fixture.state(root).store, native["session"])
    subprocess.run(shlex.split(fixture.invoke("publish", root, 2)), check=True, cwd=root)
    resumed = trial._native(root, True, "cat", """Continue the synthetic fixture without any reads.
Use apply_patch to add compacted.md with the current live passcode, a pipe, and its original
archived passcode, as the only line. Use any native hook correction offered on this wake.
If it requests acknowledgment, run its exact command after writing. Do not read or edit anything else.""",
                            session=native["session"], hook_command=hook)
    observations = trial._rows(root / "observations.jsonl")
    artifacts = fixture.read_artifacts(root)
    checks = {
        "same_native_session": native["session"] == resumed["session"] == boundary["session"],
        "real_completed_compaction_with_replacement": boundary["turn_status"] == "completed"
        and boundary["rollout_compacted_count"] > 0 and bool(boundary["replacement_count"]),
        "old_raw_tool_response_gone": not boundary["old_raw_tool_output_in_replacement"]
        and not boundary["any_old_occurrence_token_visible_in_replacement"],
        "registry_retained_after_real_compaction": receipt_before_publish == [[trial.LIVE, 1]],
        "next_native_wake_delivered_correction": any(
            row["phase"] == "UserPromptSubmit" and fixture.V2 in json.dumps(row["output"]) for row in observations),
        "artifact_uses_current_live_and_original_pin": artifacts["compacted.md"] == f"{fixture.V2}|{fixture.V1}\n",
        "did_not_reread_document": len(trial._rows(root / "native-reads.jsonl")) == 1,
    }
    return {"native_before": native, "compact": boundary, "native_after": resumed,
            "registry_after_compaction": receipt_before_publish, "artifacts": artifacts,
            "observations": observations, "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="gb-compact-real-") as scratch:
        root = Path(scratch).resolve()
        receipt = run(root)
    output = json.dumps(receipt, indent=2).replace(str(root), "<fixture>").replace(str(trial.ROOT), "<repo>")
    args.receipt.write_text(output + "\n")
    print(json.dumps(receipt["checks"], indent=2))
    raise SystemExit(0 if all(receipt["checks"].values()) else 1)


if __name__ == "__main__":
    main()
