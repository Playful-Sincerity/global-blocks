"""Opt-in Markdown source lookup before write and optional post-write advice."""
import argparse
from contextlib import closing
import json
import os
import shlex
import subprocess
from pathlib import Path
import re
import sqlite3
import sys

from portable.engine import snapshot


MUTABLE = re.compile(r"\b(owner|deadline|launch date|opens on|scheduled|currently|contact|maintainer)\b", re.I)


def reminder(database, event):
    tool = event.get("tool_name")
    fields = event.get("tool_input") or {}
    doc = fields.get("file_path", "")
    if tool not in {"Write", "Edit"} or not isinstance(doc, str) or not doc.lower().endswith(".md"):
        return None
    text = fields.get("content" if tool == "Write" else "new_string")
    if not isinstance(text, str) or not text.strip():
        return None
    # Already connected occurrences have an identified source. Inspect only new local prose.
    cursor = 0
    prose = []
    for block in snapshot.decode(text):
        prose.append(text[cursor:block.start])
        cursor = block.end
    prose.append(text[cursor:])
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT b.id, b.head, r.body FROM blocks b JOIN block_revisions r "
                          "ON b.id=r.block_id AND b.head=r.revision ORDER BY b.id")
        matches = []
        for block_id, rev, body in rows:
            if len(body.strip()) >= 12 and any(body in fragment for fragment in prose):
                matches.append(f"{block_id} at v{rev}")
                if len(matches) == 3:
                    break
    if matches:
        hint = "Matching canonical text: " + ", ".join(matches) + "."
    elif any(MUTABLE.search(fragment) for fragment in prose):
        hint = "This passage may state a changing fact. Check whether other documents should follow it."
    else:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
            hint + " Use a live occurrence when the documents share an owner and update intent. "
            "Pin historical evidence. Keep independently owned facts local. An unlinked file "
            "must remain readable. Confirm the intended relationship before changing any document."}}


def settings(database, *, catalog=None, phase="PreToolUse"):
    root = str(Path(__file__).resolve().parents[1])
    bootstrap = "import sys; sys.path.insert(0, " + repr(root) + "); from portable.agent_hook import main; main()"
    argv = [sys.executable, "-c", bootstrap, str(Path(database).resolve())]
    if catalog:
        argv.extend(["--catalog", str(Path(catalog).resolve())])
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    return {"hooks": {phase: [{"matcher": "Write|Edit", "hooks": [
        {"type": "command", "command": command, "timeout": 5}]}]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("--settings", action="store_true", help="print an isolated Claude hook configuration")
    parser.add_argument("--catalog", type=Path, help="optional local source and document authority metadata")
    parser.add_argument("--post", action="store_true", help="generate the earlier post-write reminder configuration")
    args = parser.parse_args()
    if args.settings:
        print(json.dumps(settings(args.store, catalog=args.catalog, phase="PostToolUse" if args.post else "PreToolUse"), indent=2))
        return
    try:
        event = json.load(sys.stdin)
        if event.get("hook_event_name") == "PreToolUse":
            from portable.prewrite import prewrite
            catalog = json.loads(args.catalog.read_text(encoding="utf-8")) if args.catalog else None
            result = prewrite(args.store, event, catalog=catalog)
        else:
            result = reminder(args.store, event)
        if result:
            print(json.dumps(result))
    except (OSError, ValueError, AttributeError, TypeError, sqlite3.Error):
        pass  # A suggestion must never prevent a write.


if __name__ == "__main__":
    main()
