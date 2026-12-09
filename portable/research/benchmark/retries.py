"""Measure emitted correction context under slow or absent synthetic acknowledgement."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from portable.active_codex import handle
from portable.active_delivery import ActiveDelivery, read_frame
from portable.engine import Ref, Store

BOUNDARIES = 96


def fixture(path,size):
    store=Store(path)
    delivery=ActiveDelivery(store)
    for i in range(size):
        key=f"blk_{i:026X}"
        name=f"depot-{i}.md"
        original=f"Depot {i} accepts dispatch code A{i:04d}."
        store.create_block(key,original)
        store.create_document(name,[Ref(key)])
        assert delivery.observe("author",read_frame(store,name))==1
        view=store.open(name)
        store.save(view.token,view.text.replace(f"A{i:04d}",f"B{i:04d}"),f"advance-{i}")


class PagingDelivery(ActiveDelivery):
    """The trial advances the cursor only for a batch actually passed to the client."""
    cursor = None

    def pending(self, session):
        return super().pending(session, after_block=self.cursor)


def trial(path,size,policy,ack,encoding):
    reader = ActiveDelivery(Store(path))
    pager = PagingDelivery(reader.store)
    ignored_tokens = set()
    first, exposures = {}, Counter()
    signature=None
    next_send=delay=0
    sent=set()
    acknowledged=set()
    total_tokens=messages=offered=0
    exhausted_at=None
    events=[]
    for i in range(BOUNDARIES):
        prompt=(i%16==0)
        event={"hook_event_name":"UserPromptSubmit" if prompt else "PostToolUse",
               "session_id":"author","tool_name":"apply_patch"}
        rotating = policy == "page" or (policy == "quarter_page" and (i + 1) % 4 == 0)
        delivery = pager if rotating else reader
        result=handle(delivery,event)
        text=result["hookSpecificOutput"]["additionalContext"] if result else ""
        records=[json.loads(line) for line in text.splitlines() if line.startswith("{")]
        tokens=[entry["token"] for entry in records]
        assert all(tokens) and len(tokens)==len(set(tokens))
        if i == 0 and ack == "ignore_first_page":
            ignored_tokens.update(tokens)
        ids=tuple(tokens)
        if ids!=signature:
            signature=ids
            next_send=i
            delay=1
        emit=bool(records) and (policy in ("always","page","quarter_page") or prompt or i>=next_send)
        pcs=0
        if emit:
            if rotating:
                delivery.cursor=records[-1]["block_id"]
            messages+=1
            pcs=len(encoding.encode_ordinary(text))
            total_tokens+=pcs
            offered+=len(tokens)
            for token in tokens:
                first.setdefault(token,i)
                exposures[token]+=1
                sent.add(token)
            next_send=i+delay
            delay=min(8,delay*2)
        due=[]
        eligible = first.keys() if ack=="three_boundaries_later" else tokens
        for t in eligible:
            if t not in first or t in acknowledged:
                continue
            if (ack=="immediate" or (ack=="ignore_first_page" and t not in ignored_tokens)
                    or (ack=="fourth_exposure" and exposures[t]>=4)
                    or (ack=="three_boundaries_later" and i-first[t]>=3)):
                due.append(t)
        if due:
            assert delivery.acknowledge("author",due)==len(due)
            acknowledged.update(due)
        events.append(dict(index=i,eligible=len(tokens),sent=len(tokens) if emit else 0,
                           encoded_tokens=pcs,acknowledged=len(due)))
        if len(acknowledged)==size and exhausted_at is None:
            exhausted_at=i+1
    with closing(sqlite3.connect(path)) as db:
        pending,=db.execute("""SELECT count(*) FROM active_observations o JOIN blocks b ON b.id=o.block_id
                             WHERE o.session='author' AND b.head>o.revision""").fetchone()
    assert pending==size-len(acknowledged)
    return dict(sources=size,policy=policy,ack_rule=ack,eligible_events=BOUNDARIES,
                emitted_messages=messages,unique_offers=len(sent),duplicate_bodies=offered-len(sent),
                pending=pending,acknowledged=len(acknowledged),drained_at_boundary=exhausted_at,
                emitted_tokens=total_tokens,events=events)


def main():
    import tiktoken
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paging",action="store_true",help="compare default retry with explicit rotation")
    parser.add_argument("--ignored",action="store_true",help="compare scheduling with four ignored notices")
    args=parser.parse_args()
    enc=tiktoken.get_encoding("o200k_base")
    rows=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        sizes = (128,) if args.ignored else (1,128)
        rules = ["immediate","three_boundaries_later","fourth_exposure","never"]
        policies = ("always","page" if args.paging else "coalesce")
        if args.ignored:
            rules.append("ignore_first_page")
            policies = ("always","page","quarter_page")
        for size in sizes:
            base=root/f"base-{size}.sqlite"
            fixture(base,size)
            for ack in rules:
                for policy in policies:
                    path=root/f"case-{size}-{ack}-{policy}.sqlite"
                    shutil.copyfile(base,path)
                    rows.append(trial(path,size,policy,ack,enc))
    print(json.dumps(dict(tokenizer="o200k_base", boundaries=BOUNDARIES, results=rows)))


if __name__=="__main__":
    main()
