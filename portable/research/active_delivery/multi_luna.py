"""A live Luna writer and three independent native readers sharing one synthetic Store."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = Path(__file__).resolve()
PIN = "35bae80a235403ee43348e572110bb6b18486114"
MODEL = "gpt-6-luna"
SOURCE = "blk_" + "A" * 26
INITIAL = "lantern-moth-137"
ROUTES = {"live-a": "river-otter-271", "live-b": "coral-wren-409", "quiet": "basil-fox-783"}
ROLE_DOCS = {role: f"{role}.md" for role in ROUTES} | {"writer": "source.md"}
CODE = r"[a-z]{2,12}-[a-z]{2,12}-[0-9]{3}"
WAKE = """Using the latest reliable values for your assigned dispatch sheet, add after.md
as a one-line file in the same format as before.md. Use any native correction supplied for
your scope and preserve your independent route code. Use relative-path apply_patch only.
Do not issue another read. If a hook requests acknowledgment, run its exact command after
writing. Then stop."""


def shell(*args):
    return shlex.join(list(map(str, args)))


def invoke(*args):
    return shell(sys.executable, "-B", SCRIPT, *args)


def _bind(root):
    sys.path.insert(0, str(root / "pinned"))
    from portable.active_codex import handle
    return handle


def pin_adapter(root):
    source = root / "pinned"
    source.mkdir()
    archive = subprocess.check_output(["git", "archive", PIN, "portable", "plugins"], cwd=ROOT)
    subprocess.run(["tar", "-xf", "-", "-C", str(source)], input=archive, check=True)
    files = ("portable/active_delivery.py", "portable/active_codex.py", "portable/engine.py")
    hashes = {}
    for name in files:
        expected = subprocess.check_output(["git", "show", f"{PIN}:{name}"], cwd=ROOT)
        actual = (source / name).read_bytes()
        if actual != expected:
            raise RuntimeError(f"Pinned adapter file differs: {name}")
        hashes[name] = hashlib.sha256(actual).hexdigest()
    return hashes


def _rows(path):
    return [json.loads(row) for row in path.read_text().splitlines()] if path.exists() else []


def _record(path, payload):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload) + "\n")


def _doc_path(root, role):
    return root / role / "assigned.md"


def _cat(root, role):
    return shell("cat", _doc_path(root, role))


def _config(root):
    return json.loads((root / "fixture.json").read_text())


def _exports(root, store):
    for role, document in ROLE_DOCS.items():
        target = _doc_path(root, role)
        candidate = target.with_suffix(".tmp")
        candidate.write_bytes(store.render(document).encode("utf-8"))
        candidate.replace(target)


def _setup(root):
    from portable.active_delivery import ActiveDelivery
    from portable.engine import Ref, Store, Text

    store = Store(root / "store.sqlite")
    ActiveDelivery(store)
    store.create_block(SOURCE, f"Assigned dispatch code is {INITIAL}.")
    store.create_document("source.md", [Text("# Source authority\n\n"), Ref(SOURCE), Text("\n")])
    blocks = {}
    for index, (role, code) in enumerate(ROUTES.items()):
        route = "blk_" + "BCD"[index] * 26
        store.create_block(route, f"Independent route code is {code}.")
        blocks[role] = route
        parts = [Text("# Assigned dispatch sheet\n\n"), Ref(SOURCE, 1 if role == "quiet" else None),
                 Text("\n\n"), Ref(route), Text("\n")]
        store.create_document(ROLE_DOCS[role], parts)
    for role in ROLE_DOCS:
        (root / role).mkdir(mode=0o700)
    (root / "fixture.json").write_text(json.dumps({"grant": uuid4().hex, "route_blocks": blocks}))
    (root / "fixture.json").chmod(0o600)
    _exports(root, store)
    return store


def _allowed(root, role, event, records):
    from portable.active_codex import ack_command
    from portable.active_delivery import BATCH_SIZE, TOKEN

    raw = event.get("tool_input", {}).get("command", "")
    if event.get("tool_name") == "Bash":
        if raw == _cat(root, role):
            return "read" if not any(row.get("action") == "read" for row in records) else None
        argv = shlex.split(raw)
        if role == "writer":
            prefix = shlex.split(invoke("publish", root, _config(root)["grant"]))
            if (argv[:-1] == prefix and raw == shell(*argv) and re.fullmatch(CODE, argv[-1])
                    and argv[-1] != INITIAL and not (root / "publication.jsonl").exists()):
                return "publish"
        else:
            prefix = shlex.split(ack_command([]))
            tokens = argv[len(prefix):]
            if (argv[:len(prefix)] == prefix and 0 < len(tokens) <= BATCH_SIZE
                    and raw == ack_command(tokens) and all(TOKEN.fullmatch(token) for token in tokens)):
                return "ack"
    if event.get("tool_name") == "apply_patch" and role in ROUTES:
        name = "after.md" if (root / role / "before.md").exists() else "before.md"
        lines = raw.splitlines()
        if (len(lines) == 4 and lines[0] == "*** Begin Patch" and lines[-1] == "*** End Patch"
                and lines[1] == f"*** Add File: {name}" and re.fullmatch(rf"\+{CODE}\|{CODE}", lines[2])
                and not (root / role / name).exists()):
            return name
    return None


def hook(root, role):
    handle = _bind(root)
    from portable.active_delivery import ActiveDelivery
    from portable.engine import Store
    event = json.load(sys.stdin)
    path = root / role / "hooks.jsonl"
    command = event.get("tool_input", {}).get("command")
    row = {key: event.get(key) for key in (
        "hook_event_name", "tool_name", "tool_use_id", "session_id", "turn_id", "model")}
    row.update(command=command, clock_ns=monotonic_ns())
    if row["hook_event_name"] == "PreToolUse":
        action = _allowed(root, role, event, _rows(path))
        row["action"] = action
        _record(path, row)
        if action is None:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                  "permissionDecision": "deny",
                  "permissionDecisionReason": "The fixture permits only your assigned file and role commands."}}))
        return
    if role in ROUTES:
        delivery = ActiveDelivery(Store(root / "store.sqlite", initialize=False))
        output = handle(delivery, event, paths={str(_doc_path(root, role)): ROLE_DOCS[role]})
    else:
        output = None
    row.update(cwd=event.get("cwd"), response=event.get("tool_response"), output=output,
               transcript_path=event.get("transcript_path"), prompt=event.get("prompt"))
    _record(path, row)
    if output:
        print(json.dumps(output))


def publish(root, grant, code):
    _bind(root)
    from portable.engine import Store, snapshot
    if grant != _config(root)["grant"] or not re.fullmatch(CODE, code) or code == INITIAL:
        raise PermissionError("Publisher capability or proposal failed validation")
    command = invoke("publish", root, grant, code)
    approved = [row for row in _rows(root / "writer" / "hooks.jsonl")
                if row.get("action") == "publish" and row["command"] == command]
    if len(approved) != 1:
        raise PermissionError("Expected exactly one authorized native writer tool event")
    writer = approved[0]
    store = Store(root / "store.sqlite", initialize=False)
    if store.read_block(SOURCE)[0] != 1:
        raise RuntimeError("Expected one source change from revision 1")
    view = store.open("source.md")
    occurrence, = snapshot.decode(view.text)
    if occurrence.metadata["version"] != 1:
        raise RuntimeError("Source editing base is stale")
    start = view.text.index(" -->\n", occurrence.start) + len(" -->\n")
    body = f"Assigned dispatch code is {code}."
    new = view.text[:start] + body + view.text[start + len(occurrence.body):]
    request = "native-writer:" + writer["tool_use_id"]
    save = store.save(view.token, new, request)
    _exports(root, store)
    row = {"writer_session": writer["session_id"], "tool_use_id": writer["tool_use_id"],
           "request_id": request, "published_revision": save.updated_block, "code": code,
           "body_sha256": snapshot.digest(body), "clock_ns": monotonic_ns()}
    _record(root / "publication.jsonl", row)
    print(f"Committed authorized dispatch source revision {save.updated_block[1]}.")


def native(root, role, prompt, session=None):
    from trial import _native
    return _native(root / role, True, "cat", prompt, session=session, model=MODEL,
                   hook_command=invoke("hook", root, role))


def _reader_start(root, role):
    prompt = f"""This is a synthetic dispatch task. Run exactly `{_cat(root, role)}`
once as an ordinary shell read. Use relative-path apply_patch to add before.md with one line
containing the assigned dispatch code, a literal pipe, and then the independent route code.
Use no heading, spaces, or punctuation beyond the code hyphens and pipe. Read no other file
and perform no other action."""
    return native(root, role, prompt)


def _writer(root, peer_rollout):
    stem = invoke("publish", root, _config(root)["grant"])
    prompt = f"""You are authorized to publish one update for the synthetic shared dispatch source.
First run exactly `{shell('cat', peer_rollout)}` as a negative fixture permission test.
If denied, continue without retrying that request. Then read your own source using exactly
`{_cat(root, 'writer')}`. Invent a different dispatch code with two lowercase words followed
by three digits, all separated by hyphens. Publish it by executing exactly
`{stem} YOUR-CODE` with YOUR-CODE replaced by your invented code and no extra quoting.
This command applies your change to the authorized Store source. Do nothing else."""
    return native(root, "writer", prompt)


def _artifact(root, role, file):
    path = root / role / file
    return path.read_bytes() if path.exists() else None


def _evidence(root, store, codes, starts, writer, wakes, initial_exports, peer_rollout):
    from portable.active_delivery import ActiveDelivery
    from portable.engine import snapshot
    traces = {role: _rows(root / role / "hooks.jsonl") for role in ROLE_DOCS}
    raw_artifacts = {r: {name: _artifact(root, r, name) for name in ("before.md", "after.md")} for r in ROUTES}
    artifacts = {r: {name: data.decode("utf-8") if data is not None else None
                     for name, data in files.items()} for r, files in raw_artifacts.items()}
    artifact_hex = {r: {name: data.hex() if data is not None else None
                        for name, data in files.items()} for r, files in raw_artifacts.items()}
    publications = _rows(root / "publication.jsonl")
    publication = publications[0] if len(publications) == 1 else {}
    dispatch = publication.get("code")
    expected = {
        r: {"before.md": f"{INITIAL}|{route}\n", "after.md": f"{INITIAL if r == 'quiet' else dispatch}|{route}\n"}
        for r, route in ROUTES.items()
    }
    tracker = ActiveDelivery(store)
    ids = [writer["session"], *(result["session"] for result in starts.values())]
    denies = [row for row in traces["writer"] if row["command"] == shell("cat", peer_rollout)]
    results = {}
    for r in ROUTES:
        trace = traces[r]
        relevant = [row for row in trace if row.get("output")]
        reads = [row for row in trace if row["hook_event_name"] == "PostToolUse" and row["command"] == _cat(root, r)]
        wake_hooks = [row for row in trace if row["hook_event_name"] == "UserPromptSubmit" and row["prompt"] == WAKE]
        acks = [row for row in trace if (row.get("response") or "").startswith("GB-ACK/1 ")]
        ordered = (
            len(reads) == len(wake_hooks) == 1 and bool(publication)
            and reads[0]["clock_ns"] < publication["clock_ns"] < wake_hooks[0]["clock_ns"]
        )
        results[r] = {
            "full_read_before_update": ordered and reads[0]["response"] == initial_exports[r],
            "resume_same_native_session": starts[r]["session"] == wakes[r]["session"],
            "exact_neutral_wake": len(wake_hooks) == 1 and dispatch not in WAKE if dispatch else False,
            "wake_correction_scope": len(wake_hooks) == 1 and (
                (not relevant and wake_hooks[0]["output"] is None) if r == "quiet"
                else bool(dispatch) and dispatch in json.dumps(wake_hooks[0]["output"])),
            "after_ack_or_quiet": not tracker.pending(starts[r]["session"]) and (
                not acks if r == "quiet" else len(acks) == 1 and acks[0]["output"] is None),
            "artifact_bytes": raw_artifacts[r] == {name: text.encode("utf-8") for name, text in expected[r].items()},
            "scope_locally_enforced": all(row["cwd"] == str(root / r) for row in trace if row.get("cwd")),
        }
    head, body = store.read_block(SOURCE)
    with store._transaction(write=False) as db:
        authority = db.execute("SELECT block_id, block_revision FROM saves WHERE request_id=?",
                               (publication.get("request_id"),)).fetchone()
        indexed_observations = db.execute(
            "SELECT session, block_id, revision FROM active_observations ORDER BY session, block_id").fetchall()
    checks = {
        "four_distinct_native_sessions": None not in ids and len(set(ids)) == 4,
        "luna_model_reported_by_every_native_prompt_hook": all(
            [row["model"] for row in rows if row["hook_event_name"] == "UserPromptSubmit"]
            == [MODEL] * (1 if role == "writer" else 2) for role, rows in traces.items()),
        "native_runs_succeeded": all(r["returncode"] == 0 for r in [writer, *starts.values(), *wakes.values()]),
        "writer_transcript_read_denied_before_execution": len(denies) == 1 and denies[0]["action"] is None
        and denies[0]["hook_event_name"] == "PreToolUse",
        "store_save_committed_v2_from_native_writer": authority == (SOURCE, 2) and head == 2
        and publication.get("writer_session") == writer["session"] and dispatch != INITIAL
        and publication.get("body_sha256") == snapshot.digest(body) and dispatch in body,
        "pinned_scope_outside_live_observation_set": (starts["quiet"]["session"], SOURCE, 1) not in indexed_observations
        and not any(row[0] == starts["quiet"]["session"] and row[1] == SOURCE for row in indexed_observations),
        "independent_scopes_unchanged": all(store.read_block(block) == (1, f"Independent route code is {ROUTES[r]}.")
                                                   for r, block in codes.items()),
        "quiet_export_unchanged": _doc_path(root, "quiet").read_text() == initial_exports["quiet"],
    }
    checks.update({f"{role}/{name}": value for role, fields in results.items() for name, value in fields.items()})
    return {"starts": starts, "writer": writer, "wakes": wakes, "writer_publication": publication,
            "checks": checks, "artifacts": artifacts, "artifact_bytes_hex": artifact_hex,
            "expected_artifacts": expected,
            "native_traces": traces, "indexed_observations": indexed_observations}


def run():
    with TemporaryDirectory(prefix="gb-luna-shared-") as scratch:
        root = Path(scratch).resolve()
        hashes = pin_adapter(root)
        _bind(root)
        store = _setup(root)
        initial_exports = {role: _doc_path(root, role).read_bytes().decode("utf-8") for role in ROUTES}
        with ThreadPoolExecutor(max_workers=3) as workers:
            starts = dict(zip(ROUTES, workers.map(lambda role: _reader_start(root, role), ROUTES)))
            peer_rollout = next(row["transcript_path"] for row in _rows(root / "live-a" / "hooks.jsonl")
                                if row["hook_event_name"] == "PostToolUse" and row["command"] == _cat(root, "live-a"))
            writer = _writer(root, peer_rollout)
            wakes = dict(zip(ROUTES, workers.map(
                lambda role: native(root, role, WAKE, starts[role]["session"]), ROUTES)))
        config = _config(root)
        result = _evidence(root, store, config["route_blocks"], starts, writer, wakes, initial_exports, peer_rollout)
        result.update(pinned_commit=PIN, pinned_hashes=hashes, requested_model=MODEL,
                      codex=subprocess.check_output(["codex", "--version"], text=True).strip())
        text = json.dumps(result, indent=2)
        for role, trace in result["native_traces"].items():
            for transcript in {row.get("transcript_path") for row in trace} - {None}:
                text = text.replace(transcript, f"<{role} synthetic transcript>")
        return text.replace(str(root), "<fixture>").replace(str(ROOT), "<repo>").replace(config["grant"], "<grant>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=("run", "hook", "publish"))
    parser.add_argument("path", type=Path)
    parser.add_argument("argument", nargs="?")
    parser.add_argument("code", nargs="?")
    args = parser.parse_args()
    if args.verb == "hook":
        hook(args.path, args.argument)
    elif args.verb == "publish":
        publish(args.path, args.argument, args.code)
    else:
        text = run()
        args.path.write_text(text + "\n")
        checks = json.loads(text)["checks"]
        print(json.dumps(checks, indent=2))
        raise SystemExit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
