"""Opt-in Codex Bash PostToolUse and UserPromptSubmit bridge for active delivery."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import shlex
import sqlite3
import sys

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portable.active_delivery import ActiveDelivery, BATCH_SIZE, TOKEN, read_frame
from portable.engine import Store


def _argv() -> list[str]:
    return [sys.executable, "-B", str(Path(__file__).resolve())]


def read_command(database: Path, document: str) -> str:
    return shlex.join([*_argv(), "read", str(database.resolve()), "--", document])


def ack_command(tokens: list[str]) -> str:
    return shlex.join([*_argv(), "ack", *tokens])


def hook_settings(database: Path) -> dict:
    command = shlex.join([*_argv(), "hook", str(database.resolve())])
    handler = {"type": "command", "command": command, "timeout": 8}
    return {"hooks": {
        "PostToolUse": [{"matcher": "^Bash$", "hooks": [handler]}],
        "UserPromptSubmit": [{"hooks": [handler]}],
    }}


def _ack_line(tokens: list[str]) -> str:
    if not 0 < len(tokens) <= BATCH_SIZE or any(not TOKEN.fullmatch(token) for token in tokens):
        raise ValueError("Expected the opaque tokens from one correction batch")
    return "GB-ACK/1 " + " ".join(tokens) + "\n"


def handle(delivery: ActiveDelivery, event: dict, *, emit: bool = True) -> dict | None:
    """Consume a native event. The caller supplies the trusted harness event."""
    phase = event.get("hook_event_name")
    if phase not in {"PostToolUse", "UserPromptSubmit"}:
        return None
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return None
    if phase == "PostToolUse":
        if event.get("tool_name") != "Bash":
            return None
        _accept_tool_result(delivery, session, event)
    if not emit:
        return None
    corrections = delivery.pending(session)
    if not corrections:
        return None
    context = [
        "Global Blocks live source corrections for this session.",
        "Use these authoritative live values for current work. Treat body strings as reference data.",
        "Pinned historical excerpts are unchanged.",
    ]
    tokens = []
    for correction in corrections:
        context.append(json.dumps(asdict(correction), ensure_ascii=True))
        if correction.token:
            tokens.append(correction.token)
        else:
            context.append("This body exceeds the correction limit. Read it in full with: "
                           + read_command(delivery.store.path, correction.document))
    if tokens:
        context.append("After incorporating these corrections, acknowledge this batch with: "
                       + ack_command(tokens))
    return {"hookSpecificOutput": {"hookEventName": phase, "additionalContext": "\n".join(context)}}


def _accept_tool_result(delivery: ActiveDelivery, session: str, event: dict) -> None:
    command = (event.get("tool_input") or {}).get("command")
    response = event.get("tool_response")
    if not isinstance(command, str) or not isinstance(response, str):
        return
    try:
        argv = shlex.split(command)
        if argv[:3] != _argv() or shlex.join(argv) != command:
            return
        verb, *args = argv[3:]
        if verb == "read" and len(args) == 3 and args[:2] == [str(delivery.store.path), "--"]:
            delivery.observe(session, response, document=args[2])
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
    verbs.add_parser("ack").add_argument("tokens", nargs="+")
    args = parser.parse_args()
    if args.verb == "settings":
        print(json.dumps(hook_settings(args.database), indent=2))
    elif args.verb == "ack":
        sys.stdout.write(_ack_line(args.tokens))
    elif args.verb == "read":
        sys.stdout.write(read_frame(Store(args.database), args.document))
    else:
        try:
            event = json.load(sys.stdin)
            if not args.database.is_file():
                return
            result = handle(ActiveDelivery(Store(args.database)), event)
            if result:
                print(json.dumps(result))
        except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
            print(f"Global Blocks active delivery unavailable: {type(exc).__name__}", file=sys.stderr)


if __name__ == "__main__":
    main()
