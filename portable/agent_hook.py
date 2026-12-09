"""Opt-in PostToolUse reminder for agents writing local Markdown."""
import argparse
from contextlib import closing
import json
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    args = parser.parse_args()
    try:
        result = reminder(args.store, json.load(sys.stdin))
        if result:
            print(json.dumps(result))
    except (OSError, ValueError, AttributeError, TypeError, sqlite3.Error):
        pass  # A suggestion must never prevent a write.


if __name__ == "__main__":
    main()
