"""Probe what is lost by treating compaction as a subscription end."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from portable.active_codex import handle
from portable.active_delivery import ActiveDelivery, read_frame
from portable.engine import Ref, Store, Text
from .maintenance import BLOCK

ROLES = ("live", "ended", "summary", "evicted", "pinned", "unexposed")


def trial(root, policy, target):
    store = Store(root/"data.sqlite")
    store.create_block(BLOCK, "88")
    for name, ref in (("default",Ref(BLOCK)),("history",Ref(BLOCK,1))):
        store.create_document(name,[Text("Guide limit: "),ref])
    active = ActiveDelivery(store)
    for role in ROLES:
        if role != "unexposed":
            doc = "history" if role == "pinned" else "default"
            active.observe(role, read_frame(store,doc),document=doc)
    old = "88"
    for value in ("99","110")[:target-1]:
        view = store.open("default")
        saved = store.save(view.token,view.text.replace("\n"+old+"\n","\n"+value+"\n"),"change-"+value)
        assert saved.updated_block == (BLOCK, target if value == "110" else 2)
        old = value
    rows = []
    for role in ROLES:
        closed = role == "ended" and policy != "retain"
        compacted = role in ("summary","evicted") and policy == "discard_on_compaction"
        message = None if closed or compacted else handle(active,{"hook_event_name":"UserPromptSubmit","session_id":role})
        known = None if role == "evicted" else "88"
        reread = False
        if message and role in ("live","summary","evicted"):
            lines = message["hookSpecificOutput"]["additionalContext"].splitlines()
            record, = [json.loads(s) for s in lines if s.startswith("{")]
            known = record["body"]
            active.acknowledge(role,[record["token"]])
        if role == "evicted" and known is None:
            known = store.render("default",plain=True).split()[-1]
            reread = True
        acts = role in ("live","summary","evicted","pinned")
        right = "88" if role == "pinned" else old
        rows.append(dict(role=role,offered=bool(message),reread=reread,decision=known if acts else None,
                         correct=known==right if acts else None))
    return dict(policy=policy,target=target,rows=rows)


def main():
    results=[]
    for target in (2,3):
        for policy in ("retain","end_task","discard_on_compaction"):
            with TemporaryDirectory() as tmp:
                results.append(trial(Path(tmp),policy,target))
    print(json.dumps(results,indent=2))


if __name__=="__main__":
    main()
