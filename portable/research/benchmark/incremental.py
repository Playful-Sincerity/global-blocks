"""Fresh shortlist experiment on a disposable copy of a source store."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from portable.engine import Ref, Store
from portable.prewrite_lookup import _quote, _terms, lookup, rank_candidates
from portable.research.benchmark.lookup_scale import PASSAGES, TARGETS, key, seed

SCHEMA = """
CREATE TABLE search_entries (id TEXT PRIMARY KEY, exact BLOB, normalized BLOB);
CREATE INDEX search_exact ON search_entries(exact);
CREATE INDEX search_normalized ON search_entries(normalized);
CREATE TABLE search_terms (term TEXT, id TEXT, PRIMARY KEY (term,id)) WITHOUT ROWID;
CREATE INDEX search_terms_id ON search_terms(id);
CREATE TABLE search_dirty (id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TRIGGER search_new AFTER INSERT ON blocks BEGIN
  INSERT OR IGNORE INTO search_dirty VALUES(new.id);
END;
CREATE TRIGGER search_update AFTER UPDATE OF head ON blocks WHEN old.head != new.head BEGIN
  INSERT OR IGNORE INTO search_dirty VALUES(new.id);
END;
INSERT INTO search_dirty SELECT id FROM blocks;
"""


def digest(s):
    return sha256(s.encode()).digest()


def install(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "COMMIT;")


def refresh(db, limit):
    """The caller owns the write transaction. Failure rolls back postings and queue together."""
    rows = db.execute("""
       SELECT d.id,r.body FROM search_dirty d JOIN blocks b ON b.id=d.id
       JOIN block_revisions r ON r.block_id=b.id AND r.revision=b.head
       ORDER BY d.id LIMIT ?""",(limit,)).fetchall()
    for ident,body in rows:
        terms = _terms(body)
        db.execute("DELETE FROM search_terms WHERE id=?",(ident,))
        db.executemany("INSERT INTO search_terms VALUES (?,?)",((t,ident) for t in set(terms)))
        db.execute("INSERT OR REPLACE INTO search_entries VALUES (?,?,?)",
                   (ident,digest(body.strip()),digest(json.dumps(terms))))
        db.execute("DELETE FROM search_dirty WHERE id=?",(ident,))
    return len(rows)


def update_index(path):
    total = 0
    with closing(sqlite3.connect(path)) as db:
        while True:
            with db:
                db.execute("BEGIN IMMEDIATE")
                n = refresh(db, 512)
            total += n
            if n < 512:
                break
    return total


def indexed(path, passage):
    _, statement = _quote(passage.strip())
    terms = _terms(statement)
    unique = sorted(set(terms))
    binds = [digest(statement), digest(json.dumps(terms))]
    selections = ["SELECT id FROM search_entries WHERE exact=? OR normalized=?",
                  "SELECT id FROM search_dirty"]
    if len(unique) >= 2:
        slots = ",".join("?" for _ in unique)
        selections.append("SELECT id FROM search_terms WHERE term IN ("+slots+") GROUP BY id HAVING COUNT(*)>=2")
        binds.extend(unique)
    query = ("WITH candidate(id) AS (" + " UNION ".join(selections) + ")"
             " SELECT b.id,b.head,r.body FROM candidate c JOIN blocks b ON c.id=b.id"
             " JOIN block_revisions r ON r.block_id=b.id AND r.revision=b.head")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        # One statement observes postings, dirtiness and authoritative bytes at the same revision.
        rows = db.execute(query,binds).fetchall()
    return rank_candidates(passage,rows)


def timed(fn, *args):
    start=perf_counter_ns()
    result=fn(*args)
    return result, perf_counter_ns()-start


def check(path, passages):
    rows=[]
    for p in passages:
        expected, full_ns = timed(lookup,path,p)
        actual, index_ns = timed(indexed,path,p)
        if actual != expected:
            raise AssertionError((p,"stale or divergent ranking"))
        rows.append(dict(passage=p,full_ns=full_ns,index_ns=index_ns,
                         candidates=len(actual["candidates"]),
                         digest=digest(json.dumps(actual,sort_keys=True)).hex()))
    return rows


def main():
    size=100000
    changed="Alder dispatch will resume at dawn."
    with TemporaryDirectory(prefix="gb-dirty-index-") as temp:
        path=Path(temp)/"trial.sqlite"
        seed(path,size)
        store=Store(path)
        store.create_document("source",[Ref(key(0))])
        pre_bytes=path.stat().st_size
        _, install_ns=timed(install,path)
        count, build_ns=timed(update_index,path)
        assert count==size
        built_bytes=path.stat().st_size
        initial=check(path,PASSAGES)
        base=store.open("source")
        store.save(base.token,base.text.replace(TARGETS[0],changed),"advance")
        store.create_block(key(size),changed)
        checks=[PASSAGES[0],changed]
        pending=check(path,checks)
        assert {r["id"] for r in indexed(path,changed)["candidates"]} == {key(0),key(size)}
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            assert refresh(db,1)==1
            db.rollback()
            assert db.execute("SELECT COUNT(*) FROM search_dirty").fetchone()==(2,)
        count, refresh_ns=timed(update_index,path)
        assert count==2
        refreshed=check(path,checks)
        # Emulate a batch publisher using the Store revision schema. The triggers still run.
        with closing(sqlite3.connect(path)) as db, db:
            for i in range(10,1010):
                db.execute("INSERT INTO block_revisions VALUES (?,2,?)",(key(i),f"New freight bay {i}."))
                db.execute("UPDATE blocks SET head=2 WHERE id=?",(key(i),))
        churn=check(path,[changed,"New freight bay 42."])
        count, churn_ns=timed(update_index,path)
        assert count==1000
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO block_revisions VALUES (?,3,'Forgotten source data.')",(key(42),))
            db.execute("UPDATE blocks SET head=3 WHERE id=?",(key(42),))
            db.rollback()
            assert db.execute("SELECT COUNT(*) FROM search_dirty").fetchone()==(0,)
        print(json.dumps(dict(heads=size, pre_index_bytes=pre_bytes, built_bytes=built_bytes,install_ns=install_ns,
                              build_ns=build_ns, initial=initial, pending=pending,refreshed=refreshed,
                              two_head_refresh_ns=refresh_ns, thousand_dirty=churn,
                              thousand_head_refresh_ns=churn_ns,rollback_verified=True),indent=2))


if __name__ == "__main__":
    main()
