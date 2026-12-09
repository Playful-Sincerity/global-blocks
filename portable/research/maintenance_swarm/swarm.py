"""Route two actual revisions through the existing bridge to scripted task sessions."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from portable.active_codex import handle
from portable.active_delivery import ActiveDelivery
from portable.engine import Ref, Store, Text
from .maintenance import BASICS, BLOCK, VALUES, corpus, parts

ROLES = ("live", "live", "sleep", "dropped", "pin", "other", "other", "other")
POLICIES = ("cached", "reread", "search_line", "check_revision", "broadcast", "target")
LINE = re.compile(r"How many characters per line to allow\. The default is (\d+)\.")


def compact(rev, body):
    return json.dumps([BLOCK, rev, body], separators=(",", ":"))


def run(path, guide, count, policy):
    store = Store(path)
    delivery = ActiveDelivery(store)
    store.create_block(BLOCK, "88")
    store.create_document("source", [Ref(BLOCK)])
    for name in ("live", "pin"):
        segments = list(parts(BASICS, guide))
        if name == "pin":
            segments = [Ref(BLOCK, 1) if isinstance(x, Ref) else x for x in segments]
        store.create_document(name, segments)
    store.create_document("other", [Text("The partner's fixed local setting is 88.")])
    sessions = [(f"reader-{i:03d}", ROLES[i % 8]) for i in range(count)]
    seen = dict.fromkeys((s for s,_ in sessions), 1)
    memory = dict.fromkeys(seen, "88")
    metrics = Counter()
    trace = []
    # A complete ordinary mapped read is the same enrollment evidence as the native trial.
    for session, role in sessions:
        doc = role if role in ("pin", "other") else "live"
        actual = store.render(doc)
        if policy == "target":
            name = "/fixture/" + doc + ".md"
            handle(delivery, {"session_id":session, "hook_event_name":"PostToolUse",
                   "tool_name":"Bash","tool_input":{"command":"cat "+name}, "tool_response":actual,
                   "tool_use_id":"first-"+session}, paths={name:doc})
    revision = 1
    for wake in range(1, 6):
        if wake in (2,4):
            view = store.open("source")
            old = VALUES[revision-1]
            new = VALUES[revision]
            change = view.text.replace(f"\n{old}\n", f"\n{new}\n")
            saved = store.save(view.token, change, f"release-{new}")
            revision += 1
            assert saved.updated_block == (BLOCK, revision)
        expected = str(VALUES[revision-1])
        for session, role in sessions:
            if role == "sleep" and wake < 4:
                continue
            live = role in ("live","sleep")
            metrics["wakes"] += 1
            payload = None
            if policy == "target":
                metrics["adapter_polls"] += 1
                reply = handle(delivery, {"session_id":session,"hook_event_name":"UserPromptSubmit"})
                if reply:
                    notice = reply["hookSpecificOutput"]["additionalContext"]
                    metrics["context_bytes"] += len(notice.encode())
                    entries = [json.loads(row) for row in notice.splitlines() if row.startswith("{")]
                    assert len(entries) == 1
                    record = entries[0]
                    payload = record["revision"],record["body"]
                    if live:
                        assert delivery.acknowledge(session,[record["token"]]) == 1
            elif policy == "broadcast" and seen[session] < revision:
                # Latest-only mailbox by wake. Every recipient can cheaply filter and clear it.
                payload = store.read_block(BLOCK)
                metrics["context_bytes"] += len(compact(*payload).encode())
            elif live and policy in ("reread","search_line"):
                page = store.render("live",plain=True)
                line = LINE.search(page)
                assert line
                metrics["source_reads"] += 1
                metrics["context_bytes"] += len((page if policy=="reread" else line.group()).encode())
                memory[session] = line.group(1)
            elif live and policy == "check_revision":
                metrics["revision_checks"] += 1
                with store._transaction(write=False) as db:
                    current = db.execute("SELECT head FROM blocks WHERE id=?", (BLOCK,)).fetchone()[0]
                metrics["context_bytes"] += len(str(current).encode())
                if current > seen[session]:
                    payload = store.read_block(BLOCK)
                    metrics["source_reads"] += 1
                    metrics["context_bytes"] += len(compact(*payload).encode())
            if payload:
                rev, body = payload
                assert body == expected and rev == revision
                metrics["offers"] += 1
                metrics["compact_offer_bytes"] += len(compact(rev,body).encode())
                metrics["useful" if live else "irrelevant"] += 1
                metrics["offers_"+role] += 1
                if live:
                    memory[session] = body
                seen[session] = rev
            correct = memory[session] == (expected if live else "88")
            if live:
                metrics["live_decisions"] += 1
                metrics["stale_decisions"] += int(not correct)
            elif not correct:
                raise AssertionError(f"Frozen or unrelated task was corrupted: {session}")
            trace.append([wake, session, role, memory[session], correct, bool(payload)])
    return {"policy":policy,"sessions":count, "metrics":dict(metrics),"decisions":trace}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    guide = corpus(args.repo)[BASICS]
    rows = []
    with TemporaryDirectory() as tmp:
        for count in (8,32,128):
            for policy in POLICIES:
                rows.append(run(Path(tmp)/f"{count}-{policy}.sqlite",guide,count,policy))
    print(json.dumps(rows,separators=(",",":")))


if __name__ == "__main__":
    main()
