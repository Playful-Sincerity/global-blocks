"""Experimental single-block storage adapter. No document transaction or mounting.

Requires an explicitly selected store before import. Reuses canonical resolution,
locking location and integrity primitives. UTF-8 bytes are never newline-normalized.
Existing readers normalize CRLF in chain_of; such legacy commitments are refused
if they do not match exact bytes. This experiment must not target the live store.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile

if not os.environ.get("GLOBAL_BLOCKS_HOME"):
    raise RuntimeError("Explicit GLOBAL_BLOCKS_HOME required for experimental adapter")
_home = Path(os.environ["GLOBAL_BLOCKS_HOME"]).resolve()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks-handlers"))
import _resolve
import _integrity


class StoreError(ValueError):
    pass


class Conflict(StoreError):
    pass


class RecoveryRequired(StoreError):
    pass


def _directory(block_id):
    if Path(os.environ.get("GLOBAL_BLOCKS_HOME", "")).resolve() != _home or _resolve.HOME.resolve() != _home:
        raise StoreError("Store configuration changed after import; use a fresh process")
    try:
        return _resolve.resolve(block_id)
    except (ValueError, OSError, TypeError) as exc:
        raise StoreError(f"Cannot resolve block: {exc}") from exc


@contextmanager
def _lock(directory):
    with (directory / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def _text(path):
    return path.read_bytes().decode("utf-8")


def _metadata(directory, block_id):
    meta = json.loads(_text(directory / "meta.json"))
    if not isinstance(meta, dict) or meta.get("id") != block_id:
        raise StoreError("Metadata identity does not match requested block")
    if type(meta.get("n")) is not int or meta["n"] < 1:
        raise StoreError("Invalid committed version")
    if not isinstance(meta.get("hash"), str):
        raise StoreError("Missing head commitment")
    return meta


def _history(directory, meta):
    # Exact version names, never a sorted glob that could include an orphan or gap.
    return [_integrity.hash_of(_text(directory / "versions" / f"v{n:04d}.md"))
            for n in range(1, meta["n"] + 1)]


def _snapshot(directory, block_id, version=None):
    meta = _metadata(directory, block_id)
    n = meta["n"]
    version = n if version is None else version
    if type(version) is not int or not 1 <= version <= n:
        raise StoreError("Requested version is outside committed history")
    body = _text(directory / "versions" / f"v{version:04d}.md")
    content_hash = _integrity.hash_of(body)
    hashes = _history(directory, meta)
    if hashes[-1] != meta["hash"]:
        raise StoreError("Head integrity failure")
    if n > 1 and meta.get("prev_hash") and hashes[-2] != meta["prev_hash"]:
        raise StoreError("Previous-version integrity failure")
    chain_verified = None
    if meta.get("hash_scheme") is not None:
        if meta["hash_scheme"] != _integrity.HASH_SCHEME:
            raise StoreError("Unsupported history commitment scheme")
        if _integrity.chain(hashes) != meta.get("chain"):
            raise StoreError("History integrity failure (including incompatible newline commitments)")
        chain_verified = True
    body_verified = True if version == n or chain_verified else None
    if version == n - 1 and meta.get("prev_hash"):
        if content_hash != meta["prev_hash"]:
            raise StoreError("Previous-version integrity failure")
        body_verified = True
    current = {k: meta.get(k) for k in ("origin", "title", "confidence", "authored_at")}
    return {"block_id": block_id, "version": version, "head_version": n,
            "content": body, "hash": content_hash, "body_verified": body_verified,
            "chain_verified": chain_verified,
            "provenance": current if version == n else None,
            "current_metadata": current, "provenance_scope": "current-block" if version == n else "historical-provenance-unavailable"}


def read_snapshot(block_id, version=None):
    """Read exact committed content; extra orphan versions never become head."""
    try:
        directory = _directory(block_id)
        with _lock(directory):
            return _snapshot(directory, block_id, version)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StoreError(f"Unable to read intact snapshot: {exc}") from exc


def supersede(block_id, content, expected_version, expected_hash):
    """CAS one block under the same flock as MCP. No multi-block atomicity.

    An orphan version is an explicit recovery condition, never overwritten. A
    failed metadata publication leaves that orphan for inspection. Durability
    includes fsync of files and the block directory, without promising protection
    against every hardware/filesystem failure. No epoch/notification guarantee.
    """
    if type(expected_version) is not int or not isinstance(expected_hash, str):
        raise Conflict("Expected version and hash required")
    try:
        data = content.encode("utf-8")
        directory = _directory(block_id)
        with _lock(directory):
            current = _snapshot(directory, block_id)
            if (current["version"], current["hash"]) != (expected_version, expected_hash):
                raise Conflict("Block changed since the document was opened")
            meta = _metadata(directory, block_id)
            expected_files = {f"v{n:04d}.md" for n in range(1, meta["n"] + 1)}
            actual_files = {p.name for p in (directory / "versions").iterdir()}
            if actual_files != expected_files or list(directory.glob("meta.pending.*")):
                raise RecoveryRequired("Uncommitted or unexpected files require explicit recovery")
            if content == current["content"]:
                return dict(current, changed=False)
            n = meta["n"] + 1
            target = directory / "versions" / f"v{n:04d}.md"
            with target.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            versions_fd = os.open(directory / "versions", os.O_RDONLY)
            try:
                os.fsync(versions_fd)
            finally:
                os.close(versions_fd)
            meta.update(n=n, prev_hash=meta["hash"], hash=_integrity.hash_of(content),
                        hash_scheme=_integrity.HASH_SCHEME)
            meta["chain"] = _integrity.chain(_history(directory, meta))
            fd, tmp = tempfile.mkstemp(prefix="meta.pending.", dir=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(json.dumps(meta, ensure_ascii=True, indent=1).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, directory / "meta.json")
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            return dict(_snapshot(directory, block_id), changed=True)
    except FileExistsError as exc:
        raise RecoveryRequired("Successor version already exists; recovery required") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RecoveryRequired(f"Write failed or completion uncertain; inspect store before retrying: {exc}") from exc
