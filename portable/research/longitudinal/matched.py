"""Compressed Blockify comparison: identical editor options, different advice."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from portable.engine import Conflict, Ref, Text, snapshot
from portable.prewrite_lookup import lookup
from portable.research.blockify_preview import preview
from portable.research.longitudinal import plan, run


ARCHIVE = "signed-handover"
ARCHIVE_SECTION = "Alder dispatch at the time of approval"
EDITOR = """You are the working writer for a fictional logistics project. The runner writes your
requested section edits to actual Markdown. Use only this packet and the transcript. No external
tools. Return a single valid JSON object: {"edits":{"artifact-slug":{"section-key":"paragraph"}},
"findings":{}}. Omitted existing sections stay untouched. Populate every section in new artifacts.
Isolate factual lines: put the exact applicable canonical statement alone in each factual section.
Put any scope explanation in the surrounding sections. Write finished prose for free-form sections.

All writers can choose plain text, {"live":"source-key"}, or {"pin":"source-key","revision":1}.
A live reference follows the current head; choose it when the section should stay synchronized
with the exact governing owner and scope. A pin keeps a specific source revision and provenance.
Use it when a fixed quotation requires provenance. Plain prose is valid and can be edited later.
Editorial suggestions, when present, are optional. Follow the author's decisions about whether to
connect. The print memo's author declined connecting this edition, so retain its literal quote.
The 3 November minutes quote the original Alder schedule, revision 1. Fictional dialogue
belongs to the script. The signed handover is an already-published archive with its existing
specific source revision and provenance; preserve it as an archive. Do not create new sources.
"""


class MatchedArm(run.Arm):
    def __init__(self, name, root, receipt, model):
        super().__init__(name, root, receipt, model)
        self.fields[ARCHIVE] = {"quote": ARCHIVE_SECTION}
        self.save(ARCHIVE, {"quote": {"pin": "a", "revision": 1}})

    def save(self, slug, fields):
        revision = self.docs.get(slug, (0, {}))[0] + 1
        parts = [Text(f"# {slug.replace('-', ' ').title()}\n")]
        for field, value in fields.items():
            parts.append(Text(f"\n## {self.fields[slug][field]}\n\n"))
            if isinstance(value, str):
                parts.append(Text(value))
            elif "live" in value:
                parts.append(Ref(run.block_id(value["live"])))
            else:
                parts.append(Ref(run.block_id(value["pin"]), value["revision"]))
            parts.append(Text("\n"))
        self.store.create_document(f"{slug}@{revision}", parts)
        self.docs[slug] = revision, fields

    def scores(self):
        rows = super().scores()
        reverse = {run.block_id(key): key for key in plan.SOURCES}
        plain_archive = self.articles(True)[ARCHIVE]
        for slug, annotated in self.articles(False).items():
            sections = annotated.split("\n## ")[1:]
            fields = self.docs[slug][1]
            for field, section in zip(fields, sections, strict=True):
                spans = snapshot.decode(section.split("\n\n", 1)[1])
                pin = next(({"source": reverse[occ.metadata["id"]],
                             "revision": occ.metadata["version"],
                             "occurrence": occ.metadata["token"]}
                            for occ in spans if occ.metadata["mode"] == "pinned"), None)
                field_id = f"{slug}.{field}"
                if field_id in rows:
                    rows[field_id]["pin"] = pin
                    if pin:
                        rows[field_id]["authority_ok"] = (
                            field_id == "meeting-minutes.quote"
                            and (pin["source"], pin["revision"]) == ("a", 1)
                        )
                if slug == ARCHIVE:
                    plain = plain_archive.split("\n\n", 2)[-1].rstrip("\n")
                    value = fields[field]
                    rows[field_id] = {
                        "expected": plan.HISTORICAL, "actual": plain, "source": None,
                        "live": value.get("live") if isinstance(value, dict) else None,
                        "pin": pin, "content_ok": plain == plan.HISTORICAL,
                        "authority_ok": bool(pin and (pin["source"], pin["revision"]) == ("a", 1)),
                    }
        return rows

    def prompt(self, wave, stage):
        catalog = {key: {"owner": owner, "scope": scope, "current": self.current(key),
                         "revision": self.revisions[key], "revision_1": original}
                   for key, (owner, scope, original, _) in plan.SOURCES.items()}
        sections = {slug: fields for slug, (_, fields) in self.docs.items()}
        prompt = EDITOR
        prompt += "\nComplete current catalog: " + json.dumps(catalog)
        prompt += f"\nRetired Alder default: {plan.ARCHIVED} This was superseded before the study. "
        prompt += f"Proposed and still unapproved rule: {plan.PROPOSAL}\n"
        prompt += "\nCurrent editor sections: " + json.dumps(sections)
        prompt += "\nSection purposes: " + json.dumps(self.fields)
        if stage == "write":
            prompt += "\nWrite only the new artifacts in this slot: " + json.dumps(plan.BRIEFS[wave])
            if self.name == "quiet" and wave in plan.LOOKUPS:
                prompt += "\nOptional write-time advisory: " + json.dumps(self.suggest(wave, catalog))
        else:
            prompt += (
                "\nScheduled audit. Review all existing artifacts for authority, scope, accuracy and "
                "genre. Make concrete repairs to any existing sections in this call. "
                "Use the exact applicable canonical statement alone inside repaired factual sections. "
                "If nothing needs changing, return empty edits. Do not add artifacts. Preserve fixed "
                "material and independent owners. A fixed source should never advance with a live rule."
            )
            if wave == 4:
                prompt += (
                    '\nClassify the repeated wording in "findings" with keys "friday-count" and '
                    '"blue-tins" and values "propose_shared" or "keep_separate". A new shared '
                    "policy requires owner confirmation from outside this trial.\n"
                )
                if self.name == "retrospective":
                    paths = []
                    for slug, text in self.articles(False).items():
                        path = self.root / f"{slug}.md"
                        path.write_text(text, encoding="utf-8")
                        paths.append(path)
                    advisory = preview(self.store.path, paths)
                    reverse = {run.block_id(key): key for key in plan.SOURCES}
                    for row in advisory["statements"]:
                        row["file"] = Path(row["file"]).name
                        for candidate in row["candidates"]:
                            candidate["id"] = reverse[candidate["id"]]
                    prompt += "\nOptional one-time corpus advisory: " + json.dumps(advisory)
        return prompt

    def suggest(self, wave, catalog):
        reverse = {run.block_id(key): key for key in plan.SOURCES}
        meta = {run.block_id(key): data for key, data in catalog.items()}
        candidates = {}
        for field, (query, authority) in plan.LOOKUPS[wave].items():
            passage = plan.ARCHIVED if query == "retired" else self.current(query)
            owner, scope = catalog[authority]["owner"], catalog[authority]["scope"]
            result = lookup(self.store.path, passage, owner=owner, scope=scope, source_catalog=meta)
            candidates[field] = [
                {**candidate, "id": reverse[candidate["id"]]} for candidate in result["candidates"]
            ]
        return candidates

    def apply(self, wave, stage, answer):
        allowed = set(plan.BRIEFS[wave]) if stage == "write" else set(self.docs)
        errors = []
        for slug, edits in answer["edits"].items():
            if slug not in allowed or not isinstance(edits, dict):
                errors.append(f"Unexpected artifact or edit map {slug}")
                continue
            previous = self.docs.get(slug, (0, {}))[1]
            fields = previous.copy()
            for key, value in edits.items():
                try:
                    if key not in self.fields[slug]:
                        raise ValueError("unknown section")
                    fields[key] = self.validate_action(value)
                except ValueError as exc:
                    errors.append(f"Invalid action {slug}.{key}: {exc}")
            if fields != previous:
                try:
                    self.save(slug, fields)
                except (Conflict, KeyError, ValueError) as exc:
                    errors.append(f"Store rejected {slug}: {exc}")
        if stage == "write":
            for slug in allowed:
                missing = self.fields[slug].keys() - self.docs.get(slug, (0, {}))[1].keys()
                if missing:
                    errors.append(f"Missing sections {slug}: {', '.join(sorted(missing))}")
        return errors

    def validate_action(self, value):
        if isinstance(value, str) and value.strip() and "\n#" not in value and "<!--" not in value:
            return value.strip()
        if isinstance(value, dict):
            if set(value) == {"live"}:
                source = value["live"]
                if isinstance(source, str) and source in plan.SOURCES:
                    return value
            if set(value) == {"pin", "revision"}:
                source, revision = value["pin"], value["revision"]
                if (isinstance(source, str) and source in plan.SOURCES and type(revision) is int
                        and 1 <= revision <= self.revisions[source]):
                    return value
        raise ValueError("expected plain text or an available live or pinned source")


def compare(path, model):
    path.mkdir(parents=True)
    inputs = (Path(__file__), Path(run.__file__), Path(plan.__file__))
    metadata = {"pilot": False, "compressed": True, "model_requested": model, "started": run.now(),
                "cli": subprocess.check_output(["codex", "--version"], text=True).strip(),
                "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "sha256": {source.name: sha256(source.read_bytes()).hexdigest() for source in inputs}}
    run.dump(path / "manifest.json", metadata)
    diary = path / "clock.jsonl"
    run.append(diary, {"event": "frozen", **metadata})
    with TemporaryDirectory(prefix="blockify-matched-") as temp, ThreadPoolExecutor(max_workers=3) as pool:
        arms = [MatchedArm(name, Path(temp), path, model) for name in plan.ARMS]
        start = time.monotonic()
        run.append(diary, {"event": "clock_start", "time": run.now()})
        for wave in range(len(plan.MINUTES)):
            run.append(diary, {"event": "wave_start", "wave": wave, "time": run.now(),
                              "elapsed_seconds": time.monotonic() - start})
            if wave in plan.MUTATIONS:
                for arm in arms:
                    arm.snapshot(wave, "before_mutation")
                    run.append(diary, {"event": "mutation", "wave": wave, "arm": arm.name,
                                      "time": run.now(), **arm.advance(wave)})
                    arm.snapshot(wave, "after_mutation")
            for arm in arms:
                arm.snapshot(wave, "before_write")
            records = list(pool.map(lambda arm: arm.turn(wave, "write"), arms))
            for arm in arms:
                arm.snapshot(wave, "after_write")
            if wave in plan.AUDITS:
                records += list(pool.map(lambda arm: arm.turn(wave, "maintenance"), arms))
                for arm in arms:
                    arm.snapshot(wave, "after_maintenance")
            run.append(diary, {"event": "wave_end", "wave": wave, "time": run.now(),
                              "elapsed_seconds": time.monotonic() - start,
                              "errors": {f"{r['arm']}/{r['stage']}": r["errors"] for r in records}})
        for arm in arms:
            final = path / arm.name
            final.mkdir()
            for slug, text in arm.articles(True).items():
                (final / f"{slug}.md").write_text(text, encoding="utf-8")
            run.dump(path / f"{arm.name}.final-annotated.json", arm.articles(False))
        run.append(diary, {"event": "complete", "time": run.now(),
                          "elapsed_seconds": time.monotonic() - start})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--model", default=plan.MODEL)
    args = parser.parse_args()
    compare(args.receipt.resolve(), args.model)


if __name__ == "__main__":
    main()
