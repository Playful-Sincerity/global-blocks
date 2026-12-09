"""Observe an editorial review of both arms' independently produced projections."""
from argparse import ArgumentParser
from difflib import unified_diff
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from portable.engine import snapshot
from .maintenance import BLOCK, MANAGED, VALUES, corpus, digest, gold_doc, one


def plain(text):
    for block in reversed(list(snapshot.decode(text))):
        text = text[:block.start] + block.body + text[block.end:]
    return text


def main():
    ap=ArgumentParser(description=__doc__)
    ap.add_argument("repo",type=Path)
    ap.add_argument("out",type=Path)
    args=ap.parse_args()
    docs=corpus(args.repo)
    expected={n:{p:digest(gold_doc(p,s,n)) for p,s in docs.items()} for n in VALUES}
    arms={}
    for arm in ("plain","blocks"):
        frames={}
        with TemporaryDirectory() as tmp:
            one(arm,docs,expected,Path(tmp),lambda n,frame: frames.update({n:frame}))
        arms[arm]=frames
    records=[]
    def review(label,stage,details):
        print("\n"+label+"\n"+details,flush=True)
        start=perf_counter()
        decision=input("Accept or describe a defect: ").strip()
        records.append(dict(stage=stage,label=label,seconds=round(perf_counter()-start,3),
                            decision=decision))
        if not decision.lower().startswith("accept"):
            raise SystemExit("Review stopped on an unaccepted artifact")
    counts=[]
    for name,s in arms["blocks"][88].items():
        entries=list(snapshot.decode(s))
        assert all(b.metadata["id"]==BLOCK and b.metadata["mode"]=="live"
                   and b.body=="88" for b in entries)
        assert plain(s)==docs[name]
        counts.append(f"{name}: {len(entries)} live occurrences; detached bytes match source.")
    with args.out.open("x") as out:
        review("Review block conversion", "block_setup","\n".join(counts))
        for rev,old in zip(VALUES[1:],VALUES):
            first=arms["plain"][rev]
            assert all(plain(arms["blocks"][rev][name])==first[name] for name in MANAGED)
            diff=[]
            for name in MANAGED:
                lines=unified_diff(arms["plain"][old][name].splitlines(),first[name].splitlines(),n=0)
                diff.extend([name,*[s for s in lines if s[:1] in ("-","+") and not s.startswith(("---","+++"))]])
            review(f"Review release {rev}. Both arms produced identical document bytes.",
                   f"common_{rev}","\n".join(diff))
        json.dump(records,out,indent=2)
        out.write("\n")


if __name__=="__main__":
    main()
