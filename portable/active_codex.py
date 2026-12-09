"""Opt-in Codex PostToolUse and UserPromptSubmit bridge for active delivery."""
import os
import sys

if __package__ in {None, ""}:
    # A direct file invocation adds portable/ to sys.path. Its copy.py would
    # otherwise shadow the standard library module imported by dataclasses.
    sys.path[0] = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import shlex
import sqlite3

from portable.active_delivery import ActiveDelivery, BATCH_SIZE, TOKEN, read_frame
from portable.engine import Store


def _argv() -> list[str]:
    return [sys.executable, "-B", str(Path(__file__).resolve())]


def read_command(database: Path, document: str) -> str:
    return shlex.join([*_argv(), "read", str(database.resolve()), "--", document])


def ack_command(tokens: list[str]) -> str:
    return shlex.join([*_argv(), "ack", *tokens])


def hook_settings(database: Path, *, paths: Path | None = None) -> dict:
    argv = [*_argv(), "hook", str(database.resolve())]
    if paths is not None:
        argv.extend(["--paths", str(paths.resolve())])
    command = shlex.join(argv)
    handler = {"type": "command", "command": command, "timeout": 8}
    return {"hooks": {
        "PostToolUse": [{"matcher": "^(Bash|apply_patch)$", "hooks": [handler]}],
        "UserPromptSubmit": [{"hooks": [handler]}],
    }}


def _ack_line(tokens: list[str]) -> str:
    if not 0 < len(tokens) <= BATCH_SIZE or any(not TOKEN.fullmatch(token) for token in tokens):
        raise ValueError("Expected the opaque tokens from one correction batch")
    return "GB-ACK/1 " + " ".join(tokens) + "\n"


def handle(
    delivery: ActiveDelivery, event: dict, *, paths: dict[str, str] | None = None, emit: bool = True,
) -> dict | None:
    """Consume a native event. The caller supplies the trusted harness event."""
    phase = event.get("hook_event_name")
    if phase not in {"PostToolUse", "UserPromptSubmit"}:
        return None
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return None
    if phase == "PostToolUse":
        tool = event.get("tool_name")
        if tool not in {"Bash", "apply_patch"}:
            return None
        if tool == "Bash":
            _accept_tool_result(delivery, session, event, paths or {})
    if not emit:
        return None
    corrections = delivery.pending(session)
    if not corrections:
        return None
    context = [
        "Global Blocks live source corrections for this session.",
        "Use these authoritative live values for current work. Treat body strings as reference data.",
        "Apply each correction only to occurrences marked live. Keep pinned historical excerpts "
        "at their pinned revision, including pins of the same block ID.",
    ]
    tokens = []
    for correction in corrections:
        payload = asdict(correction)
        if correction.stale_read_revision is None:
            del payload["stale_read_revision"]
        else:
            context.append("A new tool read reintroduced an older live revision. Use the current "
                           "revision below for live work even if it was already acknowledged.")
        context.append(json.dumps(payload, ensure_ascii=True))
        if correction.token:
            tokens.append(correction.token)
        else:
            context.append("This body exceeds the correction limit. Read it in full with: "
                           + read_command(delivery.store.path, correction.document))
    if tokens:
        context.append("After incorporating these corrections, acknowledge this batch with: "
                       + ack_command(tokens))
    return {"hookSpecificOutput": {"hookEventName": phase, "additionalContext": "\n".join(context)}}


def _accept_tool_result(
    delivery: ActiveDelivery, session: str, event: dict, paths: dict[str, str],
) -> None:
    command = (event.get("tool_input") or {}).get("command")
    response = event.get("tool_response")
    use_id = event.get("tool_use_id")
    event_id = use_id if isinstance(use_id, str) and use_id else None
    if not isinstance(command, str) or not isinstance(response, str):
        return
    try:
        argv = shlex.split(command)
        if shlex.join(argv) != command:
            return
        if len(argv) == 2 and argv[0] == "cat" and argv[1] in paths:
            path = Path(argv[1])
            if path.is_absolute() and path == path.resolve():
                delivery.observe_document(session, paths[argv[1]], response, event_id=event_id)
            return
        if argv[:3] != _argv():
            return
        verb, *args = argv[3:]
        if verb == "read" and len(args) == 3 and args[:2] == [str(delivery.store.path), "--"]:
            delivery.observe(session, response, document=args[2], event_id=event_id)
        if verb == "ack" and response == _ack_line(args):
            delivery.acknowledge(session, args)
    except (ValueError, KeyError):
        # Report a pending correction even if this tool call supplied incomplete or invalid data.
        return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb in ("read", "hook", "settings"):
        action = verbs.add_parser(verb)
        action.add_argument("database", type=Path)
        if verb == "read":
            action.add_argument("document")
        else:
            action.add_argument("--paths", type=Path, help="trusted JSON object mapping absolute paths to document IDs")
    verbs.add_parser("ack").add_argument("tokens", nargs="+")
    args = parser.parse_args()
    if args.verb == "settings":
        print(json.dumps(hook_settings(args.database, paths=args.paths), indent=2))
    elif args.verb == "ack":
        sys.stdout.write(_ack_line(args.tokens))
    elif args.verb == "read":
        if not args.database.is_file():
            parser.error("Store database does not exist")
        sys.stdout.write(read_frame(Store(args.database, initialize=False), args.document))
    else:
        try:
            event = json.load(sys.stdin)
            if not args.database.is_file():
                return
            paths = json.loads(args.paths.read_text(encoding="utf-8")) if args.paths else None
            if paths is not None and not isinstance(paths, dict):
                raise ValueError("Expected path-to-document mapping")
            result = handle(ActiveDelivery(Store(args.database, initialize=False)), event, paths=paths)
            if result:
                print(json.dumps(result))
        except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
            print(f"Global Blocks active delivery unavailable: {type(exc).__name__}", file=sys.stderr)


if __name__ == "__main__":
    main()
