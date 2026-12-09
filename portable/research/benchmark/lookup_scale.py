"""Compare a frozen index with the existing Markdown hook and candidate ranking."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from portable.agent_hook import settings
from portable.engine import Store
from portable.prewrite_lookup import _heads, _quote, _terms, lookup, rank_candidates

TARGETS = (
    "Orchid pickup ends at noon.", "Orchid pickup ends at noon.",
    "Logbooks are returned to the harbor office.",
    "Delivery vehicles must stop before sunset.",
    "The kiln seals are inspected on Mondays.",
)
PASSAGES = (
    "Orchid pickup ends at noon.", "Orchid collections stop at midday.",
    "Return the logbooks to the harbor office.", "Orchid pickup does not end at noon.",
    "> Orchid pickup ends at noon.", "The kiln seals are inspected on Mondays.",
    "Freight trucks have to halt by sundown.", "The costume maker is Rowan.",
)


def key(i):
    return f"blk_{i:026X}"


def seed(path, size):
    store = Store(path)
    with store._transaction() as db:
        for i in range(size):
            body = TARGETS[i] if i < len(TARGETS) else (
                f"Storage shelf {i:06d} contains lot {i:06x} in district {i % 149}.")
            db.execute("INSERT INTO blocks VALUES (?,1)", (key(i),))
            db.execute("INSERT INTO block_revisions VALUES (?,1,?)", (key(i),body))


def build(source, path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
          CREATE TABLE entries (id TEXT PRIMARY KEY, rev INTEGER, body TEXT, exact TEXT, normalized TEXT);
          CREATE TABLE posting (term TEXT, id TEXT, PRIMARY KEY(term,id)) WITHOUT ROWID;
        """)
        for ident,rev,body in _heads(source):
            terms = _terms(body)
            db.execute("INSERT INTO entries VALUES (?,?,?,?,?)",
                       (ident,rev,body,body.strip(),json.dumps(terms)))
            db.executemany("INSERT INTO posting VALUES (?,?)", ((t,ident) for t in set(terms)))
        db.execute("CREATE INDEX exact_idx ON entries(exact)")
        db.execute("CREATE INDEX normalized_idx ON entries(normalized)")


def shortlist(path, passage):
    _, statement = _quote(passage.strip())
    terms = _terms(statement)
    unique = sorted(set(terms))
    # The two direct indexes also preserve punctuation-only exact matches and repeated terms.
    with closing(sqlite3.connect(path)) as db:
        ids = {row[0] for row in db.execute("SELECT id FROM entries WHERE exact=? OR normalized=?",
                                          (statement,json.dumps(terms)))}
        if len(unique) >= 2:
            slots = ",".join("?" for _ in unique)
            ids.update(r[0] for r in db.execute(
                "SELECT id FROM posting WHERE term IN ("+slots+") GROUP BY id HAVING COUNT(*)>=2",unique))
        # Batched SQL avoids the SQLite variable ceiling even for broad queries.
        rows = []
        keys = sorted(ids)
        for first in range(0,len(keys),256):
            batch = keys[first:first+256]
            slots = ",".join("?" for _ in batch)
            rows.extend(db.execute("SELECT id,rev,body FROM entries WHERE id IN ("+slots+")",batch))
        return rows


def trial(root, size):
    source, index = root / "store.sqlite", root / "index.sqlite"
    seed(source, size)
    start = perf_counter_ns()
    build(source, index)
    build_ns = perf_counter_ns() - start
    catalog = {key(i): {"scope":"port","owner":"Orchid" if i != 1 else "Ferry"}
               for i in range(len(TARGETS))}
    meta = dict(owner="Orchid", scope="port", source_catalog=catalog)
    rows = []
    for pos, passage in enumerate(PASSAGES):
        def indexed():
            return rank_candidates(passage, shortlist(index, passage), **meta)
        fns = {"full":lambda:lookup(source,passage,**meta), "index":indexed}
        calls = ("full","index") if pos%2 == 0 else ("index","full")
        outputs, times = {}, {}
        for arm in calls:
            start = perf_counter_ns()
            outputs[arm] = fns[arm]()
            times[arm] = perf_counter_ns() - start
        if outputs["full"] != outputs["index"]:
            raise AssertionError((size,passage,"candidate or risk metadata differs"))
        candidates = outputs["full"]["candidates"]
        rows.append(dict(passage=passage, times_ns=times, ids=[c["id"] for c in candidates],
                         ranking_digest=sha256(json.dumps(outputs["full"],sort_keys=True).encode()).hexdigest()))
    record = {}
    limit = settings(source)["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
    for n in (1,8):
        event = dict(hook_event_name="PreToolUse", session_id=f"bench-{n}", tool_name="Write",
                     tool_input=dict(file_path=str(root / "guide.md"),content="\n".join(PASSAGES[:n])))
        start = perf_counter_ns()
        argv = [sys.executable,"-B","-m","portable.agent_hook",str(source)]
        try:
            p = subprocess.run(argv,input=json.dumps(event),text=True,capture_output=True,timeout=limit,check=True)
            notice = json.loads(p.stdout)["hookSpecificOutput"]
            assert notice["permissionDecision"] == "deny"
            state = "review_returned"
        except subprocess.TimeoutExpired:
            state = "configured_deadline_exceeded"
        record[n] = dict(state=state, elapsed_ns=perf_counter_ns()-start)
    return dict(heads=size, index_bytes=index.stat().st_size, build_ns=build_ns, comparisons=rows,
                hook_deadline_s=limit, fresh_hook_subprocess=record)


def main():
    data = []
    for size in (1000,10000,100000):
        with TemporaryDirectory(prefix="gb-lookup-") as temp:
            data.append(trial(Path(temp),size))
    print(json.dumps(dict(python=sys.version.split()[0],sqlite=sqlite3.sqlite_version,trials=data),indent=2))


if __name__ == "__main__":
    main()
