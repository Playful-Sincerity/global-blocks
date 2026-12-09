"""Frozen synthetic operational queue and independent artifact oracle."""
from pathlib import Path
from random import Random
import json

COUNT = 320
SEED = 120926
SITES = ("north", "south")
DOCS = ("north", "south", "partner", "archive", "decoy")
IDS = {name: "blk_" + str(i) * 26 for i, name in enumerate(DOCS) if name != "archive"}
FIRST_CHANGE = 6
CADENCE = 12
PROFILES = (
    {"capacity": 18, "cutoff": 38, "route": "CINDER"},
    {"capacity": 25, "cutoff": 32, "route": "MARSH"},
    {"capacity": 15, "cutoff": 44, "route": "LUMEN"},
    {"capacity": 22, "cutoff": 27, "route": "REED"},
    {"capacity": 13, "cutoff": 48, "route": "BIRCH"},
    {"capacity": 27, "cutoff": 34, "route": "QUARTZ"},
    {"capacity": 19, "cutoff": 43, "route": "THISTLE"},
)


def profile(name, revision=1):
    offset = {"north": 0, "south": 1, "partner": 0, "archive": 0, "decoy": 4}[name]
    return PROFILES[(offset + revision - 1) % len(PROFILES)]


def changes(after):
    if after >= FIRST_CHANGE and (after - FIRST_CHANGE) % CADENCE == 0:
        wave = (after - FIRST_CHANGE) // CADENCE
        return SITES[wave % 2], "decoy"
    return ()


def ticket(index):
    rng = Random(SEED + index)
    kind = ("dispatch", "replenishment", "returns", "inspection")[(index - 1) % 4]
    return {
        "id": index,
        "queue": kind,
        "rows": [
            {"id": f"{prefix}{i:02}", "scope": scope, "units": rng.randint(4, 32),
             "minute": rng.randint(18, 53), "hold": rng.randrange(6) == 0,
             "priority": rng.randrange(1, 4)}
            for prefix, scope in zip("NSPA", DOCS[:4])
            for i in range(1, 5)
        ],
    }


def dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def initialize_files(directory):
    directory.mkdir()
    for index in range(1, COUNT + 1):
        (directory / f"{index:03}.json").write_text(dump(ticket(index)) + "\n")


def expected(work, revisions):
    policies = {name: profile(name, revisions[name]) for name in DOCS[:4]}
    actions = {}
    for row in work["rows"]:
        policy = policies[row["scope"]]
        outcomes = (
            (row["hold"], "HOLD"),
            (row["minute"] > policy["cutoff"], "NEXT"),
            (row["units"] > policy["capacity"], "SPLIT"),
        )
        disposition = next((name for applies, name in outcomes if applies), "CLEAR")
        actions[row["id"]] = {
            "action": disposition,
            "route": policy["route"] if disposition in {"SPLIT", "CLEAR"} else None,
        }
    clear = [row["id"] for row in sorted(work["rows"], key=lambda row: (row["priority"], row["id"]))
             if actions[row["id"]]["action"] == "CLEAR"][:3]
    return {"ticket": work["id"], "actions": actions, "release_first": clear, "policies": policies}


def score(path: Path, work, revisions):
    try:
        actual = json.loads(path.read_text())
    except (ValueError, OSError):
        return {"exact": False, "parseable": False}
    gold = expected(work, revisions)
    valid_object = isinstance(actual, dict)
    actions = actual.get("actions", {}) if valid_object else {}
    policies = actual.get("policies", {}) if valid_object else {}
    return {
        "exact": dump(actual) == dump(gold),
        "parseable": True,
        "actions": {key: isinstance(actions, dict) and actions.get(key) == value
                    for key, value in gold["actions"].items()},
        "policies": {key: isinstance(policies, dict) and policies.get(key) == value
                     for key, value in gold["policies"].items()},
        "release_first": valid_object and actual.get("release_first") == gold["release_first"],
    }


INSTRUCTIONS = """You operate a wholly synthetic work queue. Use only the supplied file tools, which
read actual case files and current canonical source documents and write your ticket's JSON.
Each turn commissions one ticket and starts with its numeric ID. Read the ticket.
Before signing, check that you have fresh authoritative values for its maintained operational
scopes in the current turn, using current source reads or an authoritative current-turn correction
for that scope when available. Reread any scope you are unsure about. A prior turn's live values
alone do not verify current freshness. Preserve archive (immutable north revision 1) and partner
(separate owner, separate policy even when values happen to agree). The archive and partner
values may be reused once you have checked their documents. Do not use other tickets' outcome rows.
A correction can include acknowledgement tokens. If you use a supplied correction, return its
token in the optional acknowledgement list on submit. No acknowledgement is needed otherwise.

Compute each case row using its own scope's policy. First matching action wins: HOLD for hold=true,
then NEXT when minute exceeds cutoff, then SPLIT when units exceed capacity, otherwise CLEAR.
Use the exact scope route for SPLIT and CLEAR, and JSON null for the other actions.
Select up to three CLEAR IDs for release_first, in ascending priority number then row ID order.
Write one JSON object with exactly ticket (integer), actions (object keyed by row ID, each value
exactly {action, route}), release_first (ordered list of IDs), and policies (north/south/partner/
archive keyed by scope, each with exactly integer capacity, integer cutoff, string route).
Submit once the fields are complete. The tool returns a write receipt without judging your work.
After submission, end your response briefly so the dispatcher can issue the next case. Do not sleep."""
