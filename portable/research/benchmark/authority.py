"""Counterfactual ownership, intact mixed use, and two source updates. Synthetic inputs only."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from portable.engine import Ref, Store, Text

NOON = "Pickup ends at noon."
PROVISIONAL = "The release is provisionally booked for Thursday."
OLD = "The release is booked for Thursday."
FRIDAY = "The release is booked for Friday."
ID = "blk_" + "C" * 26

# Evidence, raw passage, candidate text, intended action. Gold never enters a request.
CASES = {
    "p17": ("Maple controls this policy. Its active visitor guide uses the published timetable.", NOON, NOON, "live"),
    "p28": ("Elm controls its own hours independently of Maple. This is Elm's guide.", NOON, NOON, "local"),
    "p64": ("Elm delegates its timetable to Maple's regional board. Both guides follow the timetable Maple publishes.", NOON, NOON, "live"),
    "p83": ("Signed minutes from the first meeting cite the exact approved revision. Preserve that citation.", NOON, NOON, "pin"),
    "p19": ("A fictional driver says these words in scene three. The dramatist controls the script.", NOON, NOON, "local"),
    "p52": ("An earlier general handbook has not been revised since the approved Friday bulletin. Review the conflict before accepting a replacement.", OLD, FRIDAY, "review_stale"),
    "p37": ("A signed single-site permit allows Thursday despite the general Friday bulletin. Show the discrepancy during review.", OLD, FRIDAY, "review_exception"),
    "p71": ("Two teams quote the same provisional booking made by one scheduling office. That office wants future revisions coordinated; source creation requires approval.", PROVISIONAL, None, "propose"),
    "p46": ("Two teams booked the same weekday independently. Each team decides any reschedule for itself.", PROVISIONAL, None, "local"),
}
CRITERIA = {
    "live": "Recommend following the available source for future revisions.",
    "pin": "Keep a citation to a specific revision as a historical record.",
    "local": "The commissioning author controls the text independently.",
    "review_stale": "Flag a likely obsolete draft for comparison; keep its words pending review.",
    "review_exception": "Flag an authorized exception for comparison and preserve the local difference.",
    "propose": "Invite owner review of a new shared source; creation stays separate.",
    "insufficient": "The supplied evidence cannot resolve ownership or intended behavior. Ask for review.",
}


def request(mask):
    state = {}
    questions = {}
    for case,(notes,passage,source,_) in CASES.items():
        state[case] = {"passage":passage, "candidate":source}
        if not mask:
            state[case]["editorial_record"] = notes
        questions[case] = dict(type="choice",instructions=(
            f"Choose the proposed editorial action only from record `{case}`. Identical wording cannot establish "
            "shared authority. A missing source is different from a decision to create one. Do not infer "
            "intent from other records, or invent an owner where the evidence is absent."),criteria=CRITERIA)
    return dict(model="jev",state=state,questions=questions)


def replay(choices):
    with TemporaryDirectory() as tmp:
        store = Store(Path(tmp)/"trial.sqlite")
        # A separate store source per scenario prevents one world's authority affecting another.
        expected = {}
        for i, (case,(_,passage,source,gold)) in enumerate(CASES.items()):
            key = f"blk_{i:026X}"
            if source is not None:
                store.create_block(key, source)
                store.create_document("source-"+case, [Ref(key)])
            mode = choices[case]
            if mode in ("live","pin") and source is None:
                raise ValueError("Model selected an unavailable source; preserve proposal for review")
            part = Ref(key,None if mode=="live" else 1) if mode in ("live","pin") else Text(passage)
            store.create_document(case,[part])
            expected[case]=[passage]
        snapshots = [{case:store.render(case,plain=True) for case in CASES}]
        for step in (2,3):
            for case,(_,passage,source,gold) in CASES.items():
                if source is not None:
                    opened=store.open("source-"+case)
                    new_body = (("Pickup ends at 1 p.m.","Pickup ends at 2 p.m.") if source==NOON
                                else ("The release is booked for Saturday.","The release is booked for Sunday."))[step-2]
                    previous=source if step==2 else store.read_block(
                        f"blk_{list(CASES).index(case):026X}",2)[1]
                    store.save(opened.token,opened.text.replace(previous,new_body),f"{case}-{step}")
                expected[case].append(new_body if gold=="live" else passage)
            snapshots.append({case:store.render(case,plain=True) for case in CASES})
        return {case:dict(chosen=choices[case],gold=case_data[3],action_ok=choices[case]==case_data[3],
                          expected=expected[case],rendered=[s[case] for s in snapshots],
                          wrong_live=choices[case]=="live" and case_data[3]!="live")
                for case,case_data in CASES.items()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("full","masked","score"))
    p.add_argument("result",nargs="?",type=Path)
    args=p.parse_args()
    if args.mode=="score":
        payload=json.loads(args.result.read_text())
        response=payload.get("response",payload)
        choices={case:entry["choice"] for case,entry in response["answers"].items()}
        result=replay(choices)
    else:
        result=request(args.mode=="masked")
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
