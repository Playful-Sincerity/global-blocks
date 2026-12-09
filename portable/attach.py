"""Recognize an explicit attachment command in newly authored local Markdown."""
import json
import re
from uuid import uuid4

from importlib import import_module
snapshot = import_module("plugins.global-blocks.filesystem.snapshot")

PREFIX = "<!-- gb-use "
COMMAND = re.compile(r"<!-- gb-use (live|pin) (" + snapshot.ID.pattern + r") v([1-9][0-9]*) -->")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _commands(text):
    fence = None
    pos = 0
    for line in text.splitlines(keepends=True):
        marker = FENCE.match(line.rstrip("\r\n"))
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif marker:
            fence = marker[1]
        elif line.startswith(PREFIX):
            yield pos
        pos += len(line)


def attach_new(db, previous, proposed):
    """Resolve commands under the existing save transaction. Existing refs keep their IDs."""
    if PREFIX not in proposed:
        return proposed
    old_literals = {line for row in json.loads(previous) if row[0] == "text"
                    for line in row[1].splitlines() if line.startswith(PREFIX)}
    parts = []
    for row in json.loads(proposed):
        if row[0] != "text":
            parts.append(row)
            continue
        text = row[1]
        start = 0
        for pos in _commands(text):
            if pos < start or text[pos:].split("\n", 1)[0].rstrip("\r") in old_literals:
                continue
            match = COMMAND.match(text, pos)
            if match is None:
                raise snapshot.Conflict("Malformed attach command")
            mode, key, rev = match.groups()
            revision = int(rev)
            result = db.execute("SELECT b.head,r.body FROM blocks b JOIN block_revisions r "
                                "ON b.id=r.block_id WHERE b.id=? AND r.revision=?", (key, revision)).fetchone()
            if result is None or (mode == "live" and result[0] != revision):
                raise snapshot.Conflict("Selected source or revision changed; repeat the lookup")
            body = result[1]
            if not text.startswith(body, match.end()):
                raise snapshot.Conflict("An attachment must contain the exact selected revision text")
            if start != pos:
                parts.append(["text", text[start:pos]])
            parts.append(["ref", key, None if mode == "live" else revision, uuid4().hex])
            start = match.end() + len(body)
        if start < len(text):
            parts.append(["text", text[start:]])
    return json.dumps(parts, ensure_ascii=False)
