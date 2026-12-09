"""Suggest Blockify candidates for explicitly named local Markdown files."""

import argparse
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from .blockify import words
from ..engine import snapshot


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
LIST = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
MARKUP = re.compile(r"^\s*[#>|<]|[\[\]`]|^ {4}|^\t")
STATEMENT = re.compile(r"[.!?]$")
CHANGEABLE = re.compile(
    r"\b(?:hours?|schedule|closes?|opens?|expires?|must|should|may|never|required|deadline|policy|"
    r"(?:each|every) (?:day|week|month|year))\b",
    re.I,
)
STOP_WORDS = set("a an and are as at be by for from in is it of on or that the this to was were with".split())


def _tokens(text: str) -> set[str]:
    return words(text) - STOP_WORDS


def _head_blocks(database: Path) -> dict[str, tuple[int, str]]:
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""
            SELECT blocks.id, revisions.revision, revisions.body FROM blocks
            JOIN block_revisions AS revisions
            ON revisions.block_id = blocks.id AND revisions.revision = blocks.head
            ORDER BY blocks.id
        """)
        return {block_id: (revision, body) for block_id, revision, body in rows}


def _statement_lines(text: str):
    # Fail closed if connected boundaries are damaged. Never treat a known
    # connected body as a new local occurrence, even when it looks identical.
    spans = iter(snapshot.decode(text))
    connected = next(spans, None)
    offset = 0
    fence = None
    comment = False
    frontmatter = False
    for line_number, line in enumerate(text.split("\n"), start=1):
        start, offset = offset, offset + len(line) + 1
        while connected is not None and connected.end <= start:
            connected = next(spans, None)
        if connected is not None and connected.start < offset:
            continue
        value = line.strip()
        if line_number == 1 and value == "---":
            frontmatter = True
            continue
        if frontmatter:
            frontmatter = value not in {"---", "..."}
            continue
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if comment or "<!--" in line:
            comment = line.rfind("<!--") > line.rfind("-->") if "<!--" in line else "-->" not in line
            continue
        if marker:
            fence = marker[1]
            continue
        if MARKUP.search(line):
            continue
        value = LIST.sub("", line).strip()
        if STATEMENT.search(value) and _tokens(value):
            yield line_number, value


def _candidates(statement: str, heads: dict[str, tuple[int, str]], head_tokens: dict[str, set[str]]) -> list[dict]:
    query = _tokens(statement)
    candidates = []
    for block_id, (revision, body) in heads.items():
        if statement == body.strip():
            candidates.append({"id": block_id, "revision": revision, "match": "exact_text"})
            continue
        tokens = head_tokens[block_id]
        shared = query & tokens
        overlap = len(shared) / len(query | tokens)
        if len(shared) >= 2 and overlap >= 0.30:
            candidates.append({"id": block_id, "revision": revision, "match": "lexical",
                               "overlap": round(overlap, 4)})
    candidates.sort(key=lambda item: (-item.get("overlap", 1.0), item["id"]))
    exact = [row for row in candidates if row["match"] == "exact_text"]
    return exact + [row for row in candidates if row["match"] == "lexical"][:2]


def preview(database: Path, files: list[Path]) -> dict:
    heads = _head_blocks(database)
    head_tokens = {block_id: _tokens(body) for block_id, (_, body) in heads.items()}
    rows, skipped = [], []
    locations = defaultdict(set)
    for file in dict.fromkeys(file.resolve() for file in files):
        try:
            statements = list(_statement_lines(file.read_bytes().decode("utf-8")))
        except (OSError, UnicodeError, snapshot.Conflict) as exc:
            skipped.append({"file": str(file), "reason": str(exc)})
            continue
        for line, statement in statements:
            key = " ".join(statement.casefold().split())
            if CHANGEABLE.search(statement):
                locations[key].add(file)
            rows.append((file, line, statement, key))

    results = []
    for file, line, statement, key in rows:
        candidates = _candidates(statement, heads, head_tokens)
        repeat_count = len(locations[key])
        flags = []
        if not candidates:
            flags.append("zero_lexical_coverage")
        if candidates or CHANGEABLE.search(statement):
            flags.append("ownership_scope_and_intent_review")
        results.append({
            "file": str(file), "line": line, "statement": statement, "candidates": candidates,
            "repeated_changeable_across_files": repeat_count if repeat_count > 1 else 0,
            "flags": flags,
        })
    return {"block_heads_considered": len(heads), "statements": results, "skipped_files": skipped}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("markdown", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        result = preview(args.store, args.markdown)
    except (OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
