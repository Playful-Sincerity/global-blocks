"""Check archived observations independently of the delivery and editing implementations."""
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).parent


def main():
    rows = json.loads(gzip.decompress((ROOT/"swarm-trace.json.gz").read_bytes()))
    summaries = json.loads((ROOT/"swarm-result.json").read_text())
    assert len(rows) == 18
    for row, summary in zip(rows,summaries,strict=True):
        decisions = row["decisions"]
        assert {k:v for k,v in row.items() if k!="decisions"} == summary
        n = row["sessions"]
        stale = 0
        wakes = set()
        delivered = 0
        for wake, session, role, value, recorded, offered in decisions:
            assert (wake,session) not in wakes
            wakes.add((wake,session))
            changing = role in {"live","sleep"}
            expected = str((88,99,99,110,110)[wake-1]) if changing else "88"
            assert recorded == (value==expected)
            stale += int(not recorded)
            delivered += int(offered)
            if row["policy"]=="target" and role in {"pin","other"}:
                assert not offered
        assert len(wakes)==37*(n//8)
        assert stale == ((2*4+2)*(n//8) if row["policy"]=="cached" else 0)
        assert delivered == row["metrics"].get("offers",0)
        assert stale == row["metrics"]["stale_decisions"]
    for row in json.loads((ROOT/"lifecycle-result.json").read_text()):
        bad=[r["role"] for r in row["rows"] if r["correct"] is False]
        assert bad == (["summary"] if row["policy"]=="discard_on_compaction" else [])
        assert all(not r["offered"] for r in row["rows"] if r["role"] in ("pinned","unexposed"))
    data=json.loads((ROOT/"maintenance-result.json").read_text())
    assert len(data["runs"])==16 and data["corpus_files"]==28 and data["direct_occurrences"]==17
    for values in data["gold_sha256_by_release"].values():
        assert len(values)==28
    before, first, second = data["gold_sha256_by_release"].values()
    for a,b in ((before,first),(first,second)):
        assert sum(a[n]!=b[n] for n in a)==4
    print("Verified all 18 routing traces, six lifecycle cases, two release manifests and 16 paired-arm runs.")


if __name__=="__main__":
    main()
