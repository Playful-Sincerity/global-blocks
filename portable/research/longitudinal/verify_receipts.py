"""Independently check timing, score inputs and final Markdown files offline."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from portable.engine import snapshot
from portable.research.longitudinal import matched, plan, run
from portable.research.longitudinal.summarize import read_lines, summarize


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_markdown(path, arm, compressed=False):
    labels = {"legacy-sheet": plan.SEED_FIELDS}
    labels.update({slug: fields for wave in plan.BRIEFS for slug, (_, fields) in wave.items()})
    if compressed:
        labels[matched.ARCHIVE] = {"quote": matched.ARCHIVE_SECTION}
    expected_artifacts = set(labels)
    rows = read_lines(path / f"{arm}.snapshots.jsonl")
    files = path / arm
    require({f.stem for f in files.glob("*.md")} == set(rows[-1]["markdown"]),
            f"{arm}: final files disagree with the rendered snapshot")
    require(set(rows[-1]["markdown"]) <= expected_artifacts, f"{arm}: unknown final artifact")
    for slug, markdown in rows[-1]["markdown"].items():
        require((files / f"{slug}.md").read_text(encoding="utf-8") == markdown,
                f"{arm}: {slug} final bytes mismatch")
    headings = {slug: {label: key for key, label in fields.items()} for slug, fields in labels.items()}
    facts = 0
    archive_key = f"{matched.ARCHIVE}.quote"
    archived_pins = []
    for row in rows:
        heads = {key: old for key, (_, _, old, _) in plan.SOURCES.items()}
        alder_head = row["heads"]["a"]
        require(1 <= alder_head <= 3, f"{arm}: invalid recorded Alder revision")
        if alder_head > 1:
            heads["a"] = plan.MUTATIONS[(3, 6)[alder_head - 2]][1]
        artifact_fields = {}
        for slug, markdown in row["markdown"].items():
            for section in markdown.split("\n## ")[1:]:
                heading, actual = section.split("\n\n", 1)
                artifact_fields[f"{slug}.{headings[slug][heading]}"] = actual.rstrip("\n")
        for field, recorded in row["scores"].items():
            slug, key = field.split(".")
            gold = plan.HISTORICAL if field == archive_key and compressed else plan.GOLD[slug][key]
            source = gold[1:] if gold.startswith("@") else None
            expected = heads[source] if source else gold
            actual = artifact_fields.get(field)
            require(recorded["expected"] == expected and recorded["actual"] == actual
                    and recorded["source"] == source and recorded["content_ok"] == (expected == actual),
                    f"{arm}: mismatched materialized field at {row['wave']}/{row['phase']}/{field}")
            pin = recorded.get("pin")
            expected_authority = actual is not None and recorded["live"] in (None, source)
            if pin or field == archive_key:
                expected_authority = (field in (archive_key, "meeting-minutes.quote")
                                      and bool(pin) and (pin["source"], pin["revision"]) == ("a", 1))
            require(recorded["authority_ok"] == expected_authority,
                    f"{arm}: mismatched authority score at {row['wave']}/{row['phase']}/{field}")
            if field == archive_key:
                archived_pins.append(pin)
            facts += 1
    result = {"artifacts": len(rows[-1]["markdown"]), "snapshot_fields_checked": facts}
    if compressed:
        annotated = json.loads((path / f"{arm}.final-annotated.json").read_text(encoding="utf-8"))
        archived = snapshot.decode(annotated[matched.ARCHIVE])
        last_pin = archived_pins[-1]
        if last_pin:
            require(len(archived) == 1, f"{arm}: final pinned archive envelope is missing")
            envelope = archived[0].metadata
            require((envelope["id"], envelope["version"], envelope["token"], envelope["mode"]) ==
                    (run.block_id(last_pin["source"]), last_pin["revision"], last_pin["occurrence"],
                     "pinned"), f"{arm}: final archive envelope and score pin disagree")
        result["archive_original_pin_unchanged"] = bool(
            archived_pins[0] and all(pin == archived_pins[0] for pin in archived_pins)
        )
        result["archive_original_pin"] = archived_pins[0]
    return result


def verify(path):
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["sha256"].items():
        source = Path(__file__).with_name(name)
        require(sha256(source.read_bytes()).hexdigest() == digest,
                f"Frozen input changed after launch: {name}")
    report = summarize(path)
    compressed = manifest.get("compressed", False)
    elapsed = report["elapsed_seconds"]
    require(elapsed is not None and (compressed or elapsed >= 3600),
            "Missing end receipt or elapsed time under an hour for the scheduled run")
    require(report["wave_count"] == len(plan.MINUTES), "Incorrect wave count")
    for wave, target in enumerate(plan.MINUTES):
        window = report["windows"][wave]
        earliest = 0 if compressed else target * 60
        require(window["wave_end"]["elapsed_seconds"] >= window["wave_start"]["elapsed_seconds"]
                >= earliest, f"Wave {wave} ran before its planned time")
    require(set(report["mutations"]) == set(plan.MUTATIONS), "Incorrect intervention waves")
    for revision, (wave, (source, body)) in enumerate(plan.MUTATIONS.items(), start=2):
        for mutation in report["mutations"][wave]:
            require(mutation["source"] == source and mutation["new"] == body
                    and mutation["receipt"]["updated_block"][1] == revision,
                    f"Invalid mutation receipt at wave {wave}")
        require({event["arm"] for event in report["mutations"][wave]} == set(plan.ARMS),
                f"Incomplete intervention at wave {wave}")

    checked = {}
    for name, arm in report["arms"].items():
        require(len(arm["threads"]) == 1, f"{name}: lost persistent thread")
        planned = {(wave, "write") for wave in range(len(plan.MINUTES))}
        planned.update((wave, "maintenance") for wave in plan.AUDITS)
        recorded = [(turn["wave"], turn["stage"]) for turn in arm["turns"]]
        require(len(recorded) == len(planned) and set(recorded) == planned,
                f"{name}: missing or duplicate writing or maintenance turns")
        checked[name] = check_markdown(path, name, compressed)
    return {"elapsed_seconds": report["elapsed_seconds"], "verified": checked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.receipt), indent=2))


if __name__ == "__main__":
    main()
