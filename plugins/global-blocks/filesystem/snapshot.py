"""Lossless connected-snapshot/save-contract experiment; NOT a filesystem.

Ordinary text lives between newline-framed HTML comments. A unique occurrence
token identifies its closer, so literal marker-like text remains body content.
Framing newlines are removed exactly, never strip()ed. Body length is deliberately
not metadata: ordinary editor saves must be able to change its length. Tokens and
metadata are immutable across a save. This format is experimental, not a protocol.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks-handlers"))
import portal_syntax

PREFIX = "<!-- gb-snapshot:"
OPEN = PREFIX + "1 "
END = "<!-- /gb-snapshot:"
ID = re.compile(rf"blk_[{portal_syntax.ID_CHARS}]{{{portal_syntax.ID_LEN}}}")
FIELDS = {"id", "version", "origin", "hash", "mode", "token"}


class Conflict(ValueError):
    """Save cannot be interpreted without risking content or provenance loss."""


def digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Block:
    metadata: dict
    body: str
    start: int
    end: int


def _validate(meta: dict) -> None:
    if not isinstance(meta, dict) or set(meta) != FIELDS:
        raise Conflict("Unsupported or incomplete block metadata")
    if not isinstance(meta["id"], str) or not ID.fullmatch(meta["id"]):
        raise Conflict("Invalid block identity")
    if type(meta["version"]) is not int or meta["version"] < 1:
        raise Conflict("Invalid version")
    if not isinstance(meta["origin"], str) or meta["mode"] not in ("live", "pinned"):
        raise Conflict("Invalid provenance or reference mode")
    if not isinstance(meta["hash"], str) or not re.fullmatch(r"[a-f0-9]{64}", meta["hash"]):
        raise Conflict("Invalid content hash")
    if not isinstance(meta["token"], str) or not re.fullmatch(r"[a-f0-9]{32}", meta["token"]):
        raise Conflict("Invalid occurrence token")


def encode(body: str, block_id: str, version: int, origin: str,
           mode: str = "live") -> str:
    """Create a readable snapshot with a distinct identity for this occurrence."""
    token = uuid.uuid4().hex
    while END + token in body:
        token = uuid.uuid4().hex
    meta = dict(id=block_id, version=version, origin=origin,
                hash=digest(body), mode=mode, token=token)
    _validate(meta)
    header = json.dumps(meta, sort_keys=True, ensure_ascii=True)
    # Keep arbitrary provenance strings from terminating an HTML comment.
    header = header.replace("<", "\\u003c").replace(">", "\\u003e").replace("-", "\\u002d")
    return OPEN + header + " -->\n" + body + "\n" + END + token + " -->"


def decode(document: str) -> list[Block]:
    """Parse complete envelopes; edited bodies retain their old hash until save."""
    blocks, offset, tokens = [], 0, set()
    while True:
        start = document.find(PREFIX, offset)
        if start < 0:
            if END in document[offset:]:
                raise Conflict("Orphan block closing marker")
            return blocks
        if END in document[offset:start] or not document.startswith(OPEN, start):
            raise Conflict("Malformed block marker")
        head_end = document.find(" -->\n", start)
        if head_end < 0:
            raise Conflict("Missing block header terminator")
        try:
            meta = json.loads(document[start + len(OPEN):head_end])
        except (ValueError, TypeError) as exc:
            raise Conflict("Malformed block metadata") from exc
        _validate(meta)
        if meta["token"] in tokens:
            raise Conflict("Duplicate occurrence token")
        tokens.add(meta["token"])
        body_start = head_end + len(" -->\n")
        closer = "\n" + END + meta["token"] + " -->"
        body_end = document.find(closer, body_start)
        if body_end < 0:
            raise Conflict("Missing or edited block closing marker")
        offset = body_end + len(closer)
        blocks.append(Block(meta, document[body_start:body_end], start, offset))


def _replace(document: str, blocks: list[Block], plain: bool) -> str:
    pieces, references, offset, length = [], [], 0, 0
    for block in blocks:
        meta = block.metadata
        value = block.body if plain else meta["id"] + (
            f"@v{meta['version']}" if meta["mode"] == "pinned" else "")
        prefix = document[offset:block.start]
        pieces.extend((prefix, value))
        length += len(prefix)
        references.append((length, length + len(value)))
        length += len(value)
        offset = block.end
    pieces.append(document[offset:])
    result = "".join(pieces)
    if not plain:
        recognized = {(m.start(), m.end()) for m in portal_syntax.PORTAL_RE.finditer(result)}
        if any(span not in recognized for span in references):
            raise Conflict("Ambiguous reference adjacency; separate blocks from surrounding text")
    return result


def plain_export(document: str) -> str:
    """Explicitly detach blocks. Nested connected snapshots are not supported."""
    result = _replace(document, decode(document), True)
    try:
        remaining = decode(result)
    except Conflict:
        remaining = []  # Marker-like literal prose is preserved, not interpreted.
    if remaining:
        raise Conflict("Nested connected snapshots require explicit detachment before export")
    return result


def plan_save(base_document: str, edited_document: str) -> dict:
    """Return canonical surrounding document and unique expected-version updates.

    This pure function does not check current store versions or commit anything.
    The eventual store must compare expected version/hash while holding its lock.
    New connected references require a separate attach operation. Whole-envelope
    deletion is accepted only when the text diff demonstrates a pure deletion;
    ambiguous replacements must be split into separate edits. This intentionally
    favors an explicit conflict over guessing whether metadata was stripped.
    """
    before, after = decode(base_document), decode(edited_document)
    old = {b.metadata["token"]: b for b in before}
    new = {b.metadata["token"]: b for b in after}
    for block in before:
        if digest(block.body) != block.metadata["hash"]:
            raise Conflict("Base snapshot body does not match its recorded hash")
    deleted = [b for token, b in old.items() if token not in new]
    if deleted:
        edits = SequenceMatcher(None, base_document, edited_document, autojunk=False).get_opcodes()
        for block in deleted:
            if not any(tag == "delete" and i <= block.start and j >= block.end
                       for tag, i, j, _, _ in edits):
                raise Conflict("Ambiguous metadata removal; delete the whole block separately")
    groups = {}
    for block in after:
        meta = block.metadata
        previous = old.get(meta["token"])
        if previous is None:
            raise Conflict("Unknown occurrence; use an explicit attach operation")
        if meta != previous.metadata:
            raise Conflict("Block identity, version, and provenance are immutable during save")
        if meta["mode"] == "pinned":
            if block.body != previous.body:
                raise Conflict("Pinned historical content cannot be edited; detach or unpin first")
            continue
        groups.setdefault(meta["id"], []).append(block)
    updates = []
    for block_id, occurrences in groups.items():
        choices = {(b.metadata["version"], b.metadata["hash"], b.body) for b in occurrences}
        if len(choices) != 1:
            raise Conflict("Duplicate live references disagree; reconcile every occurrence")
        version, content_hash, body = choices.pop()
        if digest(body) != content_hash:
            updates.append(dict(block_id=block_id, content=body,
                                expected_version=version, expected_hash=content_hash))
    return {"document": _replace(edited_document, after, False), "updates": updates}
