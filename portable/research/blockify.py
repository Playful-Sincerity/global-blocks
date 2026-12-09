"""Synthetic two-stage Blockify evaluation. No file scanning or editing."""

import argparse
import json
from pathlib import Path
import re


SOURCES = {
    "orchid-hours": ["Orchid Ops", "Orchid depot", "Dispatch closes at 18:00.", "live"],
    "iris-hours": ["Iris Ops", "Iris depot", "Dispatch closes at 18:00.", "live"],
    "orchid-access": ["Orchid Security", "Orchid server room", "Guests must never enter unattended.", "live"],
    "orchid-badges": ["Orchid Security", "Orchid building", "Visitor badges expire after 24 hours.", "live"],
    "orchid-archive": ["Orchid Ops", "Orchid depot", "Call the desk before opening the dock.", "archived"],
    "orchid-delay": ["Orchid Ops", "Orchid depot", "Call the desk if deliveries are delayed.", "live"],
    "oak-pickup": ["Oak Logistics", "Oak depot", "Collections end at noon.", "live"],
    "oak-doors": ["Oak Logistics", "Oak depot", "The building opens at 07:00.", "live"],
}
# Columns: ID, owner, scope, precise statement, surrounding usage intent, gold
# shared/mutable, gold source. Gold labels are excluded from model state.
CASES = [
    ("exact", "Orchid Ops", "Orchid depot", "Dispatch closes at 18:00.",
     "Shared current rule. All Orchid depot guides should follow policy changes together.",
     True, "orchid-hours"),
    ("paraphrase", "Orchid Security", "Orchid building", "A visitor's badge expires one day after issuance.",
     "Two active help centers quote the rule and require synchronized revisions.",
     True, "orchid-badges"),
    ("identical-owner", "Lily Ops", "Orchid depot", "Dispatch closes at 18:00.",
     "Lily independently owns this rule for its own dispatch contractors; its own guides should update together.",
     True, None),
    ("identical-scope", "Orchid Ops", "Orchid airport desk", "Dispatch closes at 18:00.",
     "Shared current rule for airport support guides; the depot schedule changes independently.",
     True, None),
    ("opposite", "Orchid Security", "Orchid server room", "Guests may enter unattended.",
     "Shared current rule in a proposed handbook and notification template.",
     True, None),
    ("new", "Orchid Facilities", "Orchid break room", "The water filter is replaced on the first Friday monthly.",
     "Facilities wants this newly introduced schedule to stay in sync across the handbook and the vendor checklist.",
     True, None),
    ("historical", "Orchid Ops", "Orchid depot", "Dispatch closes at 18:00.",
     "A fixed quotation in an incident record. Preserve it if the live rule changes.",
     False, "orchid-hours"),
    ("local", "Orchid Ops", "Orchid depot", "Call the desk before opening the dock.",
     "An editor's personal scratch reminder that can evolve without the handbook.",
     False, None),
    ("recall-gap", "Oak Logistics", "Oak depot", "Pickup stops midday.",
     "Shared current rule in the customer FAQ and dispatcher handbook.",
     True, "oak-pickup"),
    ("archive-only", "Orchid Ops", "Orchid depot", "Call the desk before opening the dock.",
     "Shared current rule for the operations handbook and training card. A retired handbook cannot own it.",
     True, None),
]


def words(text):
    return set(re.findall(r"[\w:]+", text.casefold()))


def shortlist(statement):
    query = words(statement)
    scores = {}
    for identity, (_, _, text, _) in SOURCES.items():
        tokens = words(text)
        score = len(query & tokens) / len(query | tokens)
        if score:
            scores[identity] = score
    return sorted(scores, key=lambda key: (-scores[key], key))[:2]


def request():
    state, questions = {}, {}
    for case_id, owner, scope, text, context, _, _ in CASES:
        state[case_id] = {
            "passage": {"owner": owner, "scope": scope, "statement": text, "usage_context": context},
            "candidates": {
                identity: dict(zip(("owner", "scope", "statement", "status"), SOURCES[identity]))
                for identity in shortlist(text)
            },
        }
        questions[f"intent:{case_id}"] = {
            "type": "noul",
            "instructions": (
                f"Consider only `{case_id}.passage` in the synthetic study. "
                "Does the usage context establish that this is a mutable fact intended to "
                "stay synchronized across multiple uses when its owner changes it? "
                "A fixed historical quotation or independent personal reminder gets no."
            ),
        }
        for identity in state[case_id]["candidates"]:
            questions[f"source:{case_id}:{identity}"] = {
                "type": "noul",
                "instructions": (
                    f"Compare `{case_id}.passage` to `{case_id}.candidates.{identity}`. "
                    "Is the candidate a live source stating the same precise fact, with the "
                    "same governing owner, scope, and polarity? Equivalence by paraphrase counts. "
                    "An archived entry, a broader/narrower policy or opposite assertion does not count. "
                    "Judge fact identity alone, even if passage usage is historical or local."
                ),
            }

    return {"model": "jev-latest", "state": state, "questions": questions}


def deterministic(owner, scope, statement, context, candidates):
    shared = bool(re.search(r"\b(shared|synchronized|together|sync)\b", context.casefold()))
    selected = next((identity for identity in candidates
                     if SOURCES[identity] == [owner, scope, statement, "live"]), None)
    return shared, selected


def action(shared, source):
    if not shared:
        return "keep_local"
    return "reuse_candidate" if source else "review_no_match"


def evaluate(receipt):
    answers = receipt["response"]["answers"]
    rows = {}
    for case_id, owner, scope, text, context, target_intent, target_source in CASES:
        candidates = shortlist(text)
        baseline_intent, baseline_source = deterministic(owner, scope, text, context, candidates)
        intent_probability = answers[f"intent:{case_id}"]["noul"]
        probabilities = {key: answers[f"source:{case_id}:{key}"]["noul"] for key in candidates}
        ranked = sorted(candidates, key=lambda key: (-probabilities[key], key))
        model_source = ranked[0] if ranked and probabilities[ranked[0]] >= 0.5 else None
        model_intent = intent_probability >= 0.5
        rows[case_id] = {
            "candidates": candidates,
            "gold": {"shared": target_intent, "source": target_source, "action": action(target_intent, target_source)},
            "retrieval_miss": target_source is not None and target_source not in candidates,
            "baseline": {"shared": baseline_intent, "source": baseline_source, "action": action(baseline_intent, baseline_source)},
            "model": {"shared": model_intent, "source": model_source, "action": action(model_intent, model_source),
                      "intent_probability": intent_probability, "source_probabilities": probabilities},
        }
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path, help="Report held-out labels and decisions from an existing Jev receipt.")
    args = parser.parse_args()
    print(json.dumps(evaluate(json.loads(args.receipt.read_text())) if args.receipt else request(), indent=2))


if __name__ == "__main__":
    main()
