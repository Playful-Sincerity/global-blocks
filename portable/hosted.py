"""Read a synthetic, read-only GitHub Gist authority into a local block store."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from portable.engine import Conflict, Store, snapshot


def fetch(gist: str, commit: str | None = None):
    if not re.fullmatch(r"[0-9a-f]{32}", gist):
        raise ValueError("Expected a GitHub Gist ID")
    if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid Gist revision")
    suffix = "/" + commit if commit else ""
    req = Request(f"https://api.github.com/gists/{gist}{suffix}", headers={
        "Accept": "application/vnd.github+json", "Cache-Control": "no-cache",
        "User-Agent": "Global-Blocks-prototype"})
    with urlopen(req, timeout=8) as response:
        body = response.read(2_000_001)
    if len(body) > 2_000_000:
        raise ValueError("Fixture exceeds the read limit")
    return json.loads(body)


def ingest(store: Store, gist: str, response: dict) -> tuple[int, str]:
    """Publish one verified next revision and its downloadable snapshot together."""
    if response["id"] != gist:
        raise ValueError("Wrong Gist")
    files = response["files"]
    if any(files[name].get("truncated") for name in ("block.json", "brief.md")):
        raise ValueError("Incomplete file")
    record = json.loads(files["block.json"]["content"])
    doc = files["brief.md"]["content"]
    block, = snapshot.decode(doc)
    key, rev, body = record["id"], record["revision"], record["text"]
    if (type(rev) is not int or rev < 1 or record["format"] != "gb-hosted-trial-1"
            or not snapshot.ID.fullmatch(key) or record["digest"] != snapshot.digest(body)
            or block.body != body or block.metadata["id"] != key
            or block.metadata["version"] != rev or block.metadata["hash"] != record["digest"]
            or block.metadata["origin"] != "block.json"):
        raise ValueError("The hosted block and document do not agree")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS hosted_downloads (
            source TEXT, id TEXT, revision INTEGER, document TEXT, PRIMARY KEY(source, revision))""")
        old = db.execute("SELECT id, revision, document FROM hosted_downloads WHERE source=? "
                         "ORDER BY revision DESC LIMIT 1", (gist,)).fetchone()
        head = db.execute("SELECT head FROM blocks WHERE id=?", (key,)).fetchone()
        if old and old[0] == key and old[1] == rev and old[2] == doc and head == (rev,):
            return rev, "current"
        if old is None:
            if head or rev != 1 or record["parent_digest"] is not None:
                raise Conflict("Initial sync requires the first revision and an unclaimed local block ID")
            db.execute("INSERT INTO blocks VALUES (?, 1)", (key,))
        else:
            if old[0] != key or head != (old[1],) or rev != old[1] + 1:
                raise Conflict("Divergence or missing predecessor; cached content retained")
            previous = db.execute("SELECT body FROM block_revisions WHERE block_id=? AND revision=?",
                                  (key, old[1])).fetchone()[0]
            if record["parent_digest"] != snapshot.digest(previous):
                raise Conflict("Parent digest differs")
            db.execute("UPDATE blocks SET head=? WHERE id=?", (rev, key))
        db.execute("INSERT INTO block_revisions VALUES (?, ?, ?)", (key, rev, body))
        db.execute("INSERT INTO hosted_downloads VALUES (?, ?, ?, ?)", (gist, key, rev, doc))
    return rev, "updated"


def cached(path: Path, gist: str):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT revision,document FROM hosted_downloads WHERE source=? "
                         "ORDER BY revision DESC LIMIT 1", (gist,)).fetchone()
    if row is None:
        raise ValueError("No cached copy for this source")
    return row


def pull(path: Path, gist: str, fetcher=fetch):
    latest = fetcher(gist)
    latest_rev = json.loads(latest["files"]["block.json"]["content"])["revision"]
    if type(latest_rev) is not int or latest_rev < 1:
        raise ValueError("Invalid remote revision")
    store = Store(path)
    with closing(sqlite3.connect(path)) as db:
        ready = db.execute("SELECT 1 FROM sqlite_schema WHERE name='hosted_downloads'").fetchone()
        local = db.execute("SELECT max(revision) FROM hosted_downloads WHERE source=?",
                           (gist,)).fetchone()[0] if ready else None
    missing = latest_rev - (local or 0) - 1
    if missing > 0:
        history = latest.get("history", [])
        if missing >= len(history):
            raise Conflict("The advertised history is too short to verify the missing revisions")
        for entry in reversed(history[1:missing + 1]):
            ingest(store, gist, fetcher(gist, entry["version"]))
    return ingest(store, gist, latest)


def inspect_download(path: Path, gist: str, submitted: str):
    """Compare an offline file with its trusted historical copy and current source."""
    blocks = snapshot.decode(submitted)
    if len(blocks) != 1:
        raise Conflict("This trial requires one connected occurrence")
    meta = blocks[0].metadata
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        base = db.execute("SELECT document FROM hosted_downloads WHERE source=? AND id=? AND revision=?",
                          (gist, meta["id"], meta["version"])).fetchone()
        head = db.execute("SELECT revision,document FROM hosted_downloads WHERE source=? "
                          "ORDER BY revision DESC LIMIT 1", (gist,)).fetchone()
    if not base or not head or snapshot.decode(base[0])[0].metadata != meta:
        raise Conflict("The source cannot verify the snapshot metadata")
    if submitted == head[1]:
        state = "current"
    elif submitted == base[0]:
        state = "can-refresh"
    elif head[0] == meta["version"]:
        state = "local-edit"
    else:
        state = "review"
    return {"state": state, "base_revision": meta["version"], "current_revision": head[0],
            "base": base[0], "current": head[1], "proposal": submitted}


def refresh(path: Path, gist: str):
    try:
        rev, state = pull(path, gist)
    except (URLError, TimeoutError, ConnectionError) as exc:
        rev, _ = cached(path, gist)
        print(f"Last known revision {rev}; refresh failed ({type(exc).__name__})",
              file=sys.stderr, flush=True)
        return 2
    print(f"{state} v{rev}", flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["pull", "watch", "read", "download", "inspect-download"])
    parser.add_argument("gist")
    parser.add_argument("store", type=Path)
    parser.add_argument("--output", type=Path, help="fresh filename for download")
    parser.add_argument("--input", type=Path, help="downloaded Markdown file for review")
    parser.add_argument("--interval", type=int, default=60, help="watch interval in seconds (minimum 5)")
    args = parser.parse_args()
    if args.interval < 5:
        parser.error("watch interval must be at least five seconds")
    if (args.command == "inspect-download") != bool(args.input):
        parser.error("inspect-download requires --input")
    if (args.command == "download") != bool(args.output):
        parser.error("download requires --output and the other commands omit it")
    try:
        if args.command == "pull":
            return refresh(args.store, args.gist)
        if args.command == "watch":
            delay = args.interval
            try:
                while True:
                    status = refresh(args.store, args.gist)
                    delay = args.interval if status == 0 else min(max(args.interval, 300), delay * 2)
                    time.sleep(delay)
            except KeyboardInterrupt:
                return 0
        elif args.command == "inspect-download":
            print(json.dumps(inspect_download(args.store, args.gist, args.input.read_bytes().decode("utf-8")), indent=2))
        else:
            rev, doc = cached(args.store, args.gist)
            if args.output:
                with args.output.open("xb") as output:
                    output.write(doc.encode("utf-8"))
                print(f"Downloaded v{rev}")
            else:
                sys.stdout.buffer.write(doc.encode("utf-8"))
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
