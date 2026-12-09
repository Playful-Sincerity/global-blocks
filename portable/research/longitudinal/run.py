"""Live, matched synthetic authoring study. Run as a module from the repo root."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from portable.engine import Conflict, Ref, Store, Text
from portable.prewrite_lookup import lookup
from portable.research.blockify_preview import preview
from portable.research.longitudinal import plan

PLAN_PATH = Path(plan.__file__)
REPO = PLAN_PATH.resolve().parents[3]


def now():
    return datetime.now(timezone.utc).isoformat()


def append(path, entry):
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(entry, ensure_ascii=False) + "\n")
        output.flush()


def dump(path, entry):
    path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def block_id(key):
    return "blk_" + {"a": "1", "b": "2", "r": "3", "x": "4"}[key] * 26


def decode(raw):
    text = raw.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[1][:-3]
    answer = json.loads(text)
    if not isinstance(answer, dict) or set(answer) - {"edits", "findings"}:
        raise ValueError("Expected edits and optional findings")
    if not isinstance(answer.get("edits"), dict) or not isinstance(answer.get("findings", {}), dict):
        raise ValueError("Edits and findings must be mappings")
    return answer


class Arm:
    def __init__(self, name, root, receipt, model):
        self.name = name
        self.root = root / name
        self.root.mkdir()
        self.receipt = receipt
        self.model = model
        self.thread = None
        self.store = Store(self.root / "state.sqlite")
        self.fields = {"legacy-sheet": plan.SEED_FIELDS.copy()}
        self.docs = {}
        self.revisions = {key: 1 for key in plan.SOURCES}
        self.agent_dir = self.root / "cli"
        self.agent_dir.mkdir()
        for key, (_, _, old, _) in plan.SOURCES.items():
            self.store.create_block(block_id(key), old)
            self.store.create_document(f"source/{key}", [Ref(block_id(key))])
        self.save("legacy-sheet", plan.SEED["legacy-sheet"])

    def save(self, slug, fields):
        revision = self.docs.get(slug, (0, {}))[0] + 1
        parts = [Text(f"# {slug.replace('-', ' ').title()}\n")]
        for field, value in fields.items():
            parts.append(Text(f"\n## {self.fields[slug][field]}\n\n"))
            parts.append(Text(value) if isinstance(value, str) else Ref(block_id(value["live"])))
            parts.append(Text("\n"))
        self.store.create_document(f"{slug}@{revision}", parts)
        self.docs[slug] = revision, fields

    def advance(self, wave):
        key, new = plan.MUTATIONS[wave]
        old_revision, old = self.store.read_block(block_id(key))
        view = self.store.open(f"source/{key}")
        if view.text.count(old) != 1 or not new:
            raise RuntimeError(f"Mutation {wave} has no unique editable source")
        receipt = self.store.save(view.token, view.text.replace(old, new), f"bulletin-{wave}")
        if receipt.updated_block != (block_id(key), old_revision + 1):
            raise RuntimeError(f"Mutation {wave} did not commit the expected head")
        self.revisions[key] = old_revision + 1
        return {"source": key, "old": old, "new": new, "receipt": asdict(receipt)}

    def articles(self, plain):
        return {slug: self.store.render(f"{slug}@{rev}", plain=plain)
                for slug, (rev, _) in self.docs.items()}

    def current(self, key):
        return self.store.read_block(block_id(key))[1]

    def scores(self):
        rows = {}
        for slug, expected in plan.GOLD.items():
            if slug not in self.fields:
                continue
            revision, fields = self.docs.get(slug, (0, {}))
            body = self.store.render(f"{slug}@{revision}", plain=True) if revision else ""
            # The editor is section-based. Assert its materialized order and titles.
            sections = body.split("\n## ")[1:]
            materialized = dict(zip(fields, (section.split("\n\n", 1)[1].rstrip("\n")
                                             for section in sections), strict=True))
            for field, requirement in expected.items():
                source = requirement[1:] if requirement.startswith("@") else None
                expected_body = self.current(source) if source else requirement
                value = fields.get(field)
                link = value.get("live") if isinstance(value, dict) else None
                visible = materialized.get(field)
                rows[f"{slug}.{field}"] = {
                    "expected": expected_body, "actual": visible,
                    "source": source, "live": link,
                    "content_ok": visible == expected_body,
                    "authority_ok": value is not None and (link is None or link == source),
                }
        return rows

    def snapshot(self, wave, phase):
        append(self.receipt / f"{self.name}.snapshots.jsonl", {
            "wave": wave, "phase": phase, "time": now(), "heads": self.revisions,
            "markdown": self.articles(True), "scores": self.scores(),
        })

    def prompt(self, wave, stage):
        catalog = {key: {"owner": owner, "scope": scope, "current statement": self.current(key)}
                   for key, (owner, scope, _, _) in plan.SOURCES.items()}
        can_link = self.name == "quiet" or (self.name == "retrospective" and wave >= 4)
        prompt = (
            "You are the working writer for a wholly fictional logistics project. Use only this packet "
            "and the transcript. You can read the complete sources and current drafts below. "
            "The runner writes your requested section edits to actual Markdown. Use no external tools. "
            "Return one valid JSON object only: {\"edits\":{\"artifact-slug\":{\"section-key\":\"paragraph text\"}},"
            "\"findings\":{}}. Existing sections you omit stay untouched. For a new artifact, "
            "supply every listed section. Each factual section should reproduce the applicable canonical "
            "statement verbatim, with contextual wording in the other sections. Write the free-form "
            "sections as useful finished prose. Never introduce new section keys.\n"
        )
        if can_link:
            prompt += (
                'In this editor you can also submit {"live":"source-key"} instead of text in a section. '
                "The whole section then updates automatically with that source; any text edit replaces "
                "that section. Use this only when that exact owner and scope should govern future "
                "editions. A suggestion is optional and never approval. You may always use plain prose.\n"
            )
        prompt += "\nCurrent source catalog (all arms): " + json.dumps(catalog)
        prompt += f"\nRetired Alder default: {plan.ARCHIVED} It was superseded before this study. "
        prompt += f"Proposed wording (still unapproved): {plan.PROPOSAL}\n"
        statuses = {slug: fields for slug, (_, fields) in self.docs.items()}
        prompt += "\nCurrent editor sections (literal text or saved references): " + json.dumps(statuses)
        prompt += "\nSection purposes: " + json.dumps(self.fields)
        if stage == "write":
            briefs = plan.BRIEFS[wave]
            prompt += "\nNew work for this slot. Edit these artifacts only: " + json.dumps(briefs)
            if self.name == "quiet" and wave in plan.LOOKUPS:
                by_id = {block_id(key): key for key in plan.SOURCES}
                meta = {block_id(key): {"owner": row["owner"], "scope": row["scope"]}
                        for key, row in catalog.items()}
                hints = {}
                for field, (query, authority) in plan.LOOKUPS[wave].items():
                    passage = plan.ARCHIVED if query == "retired" else self.current(query)
                    result = lookup(self.store.path, passage, owner=catalog[authority]["owner"],
                                    scope=catalog[authority]["scope"], source_catalog=meta)
                    hints[field] = [{**candidate, "id": by_id[candidate["id"]]}
                                    for candidate in result["candidates"]]
                prompt += "\nOptional write-time lookup results (candidate retrieval may be wrong): "
                prompt += json.dumps(hints)
        else:
            prompt += (
                "\nScheduled maintenance now. Audit every existing artifact against source scope, genre "
                "and status. Repair stale or wrongly synchronized policy and preserve legitimate local "
                "text. You may update any existing section. Do not add new artifacts in this call. "
                "Use the exact applicable canonical statement alone inside repaired factual sections. "
                "Keep approved fixed records and published dialogue intact. If no repairs are needed, "
                "return an empty edits mapping.\n"
            )
            if wave == 4:
                prompt += (
                    'For the two repeated wordings report editorial decisions in "findings" with keys '
                    '"friday-count" and "blue-tins". Each value is "propose_shared" or "keep_separate". '
                    "Treat a new shared policy as a proposal only. No owner has approved creating a source.\n"
                )
                if self.name == "retrospective":
                    paths = []
                    for slug, text in self.articles(False).items():
                        path = self.root / f"{slug}.md"
                        path.write_text(text, encoding="utf-8")
                        paths.append(path)
                    review = preview(self.store.path, paths)
                    for row in review["statements"]:
                        row["file"] = Path(row["file"]).name
                    prompt += "\nOne-time retrospective candidate scan (review intent and authority): "
                    prompt += json.dumps(review)
        return prompt

    def apply(self, wave, stage, answer):
        allow_link = self.name == "quiet" or (self.name == "retrospective" and wave >= 4)
        allowed = set(plan.BRIEFS[wave]) if stage == "write" else set(self.docs)
        errors = []
        for slug, edits in answer["edits"].items():
            if slug not in allowed or not isinstance(edits, dict):
                errors.append(f"Unexpected artifact or edit map {slug}")
                continue
            fields = self.docs.get(slug, (0, {}))[1].copy()
            for key, val in edits.items():
                good_text = isinstance(val, str) and val.strip() and "\n#" not in val and "<!--" not in val
                good_link = (allow_link and isinstance(val, dict) and set(val) == {"live"}
                             and isinstance(val["live"], str) and val["live"] in plan.SOURCES)
                if key not in self.fields[slug] or not (good_text or good_link):
                    errors.append(f"Invalid editor action {slug}.{key}")
                    continue
                fields[key] = val.strip() if good_text else val
            if fields != self.docs.get(slug, (0, {}))[1]:
                try:
                    self.save(slug, fields)
                except (Conflict, KeyError, ValueError) as exc:
                    errors.append(f"Store rejected {slug}: {exc}")
        for slug in allowed if stage == "write" else ():
            missing = self.fields[slug].keys() - self.docs.get(slug, (0, {}))[1].keys()
            if missing:
                errors.append(f"Missing sections {slug}: {', '.join(sorted(missing))}")
        return errors

    def turn(self, wave, stage):
        if stage == "write":
            self.fields.update({slug: fields for slug, (_, fields) in plan.BRIEFS[wave].items()})
        prompt = self.prompt(wave, stage)
        command = [
            "codex", "exec", "--ignore-user-config", "--disable", "memories",
            "-c", "project_doc_max_bytes=0", "-c", 'approval_policy="never"',
            "-c", 'model_reasoning_effort="low"', "--skip-git-repo-check",
            "-s", "read-only", "-m", self.model, "-C", str(self.agent_dir), "--json",
        ]
        if self.thread:
            command.extend(["resume", self.thread, "-"])
        else:
            command.append("-")
        start = time.monotonic()
        record = {"arm": self.name, "wave": wave, "stage": stage, "start": now(), "prompt": prompt,
                  "thread_before": self.thread}
        try:
            result = subprocess.run(command, input=prompt, text=True, capture_output=True,
                                    cwd=self.agent_dir, timeout=120)
            stdout, stderr, code, timeout = result.stdout, result.stderr, result.returncode, False
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or b"").decode("utf-8", errors="replace")
            stderr = (exc.stderr or b"").decode("utf-8", errors="replace")
            code, timeout = None, True
        record.update(end=now(), cli_seconds=round(time.monotonic() - start, 3),
                      exit=code, timeout=timeout, stderr=stderr, stdout=stdout)
        try:
            events = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
            threads = [event["thread_id"] for event in events if event["type"] == "thread.started"]
            if threads:
                if self.thread and self.thread != threads[-1]:
                    raise ValueError("Unexpected resume thread")
                self.thread = threads[-1]
            record["thread_after"] = self.thread
            for event in events:
                if event["type"] == "turn.completed":
                    record["raw_usage"] = event["usage"]
            items = [event["item"] for event in events if event["type"] == "item.completed"]
            messages = [item["text"] for item in items if item["type"] == "agent_message"]
            tools = [item["type"] for item in items if item["type"] not in {"agent_message", "reasoning"}]
            if code or timeout or tools or not messages or not record.get("raw_usage"):
                raise ValueError(f"Unusable CLI turn, tools={tools}")
            answer = decode(messages[-1])
            record["answer"] = answer
            record["errors"] = self.apply(wave, stage, answer)
        except (ValueError, KeyError, IndexError) as exc:
            record["errors"] = [str(exc)]
        append(self.receipt / f"{self.name}.turns.jsonl", record)
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--model", default=plan.MODEL)
    args = parser.parse_args()
    receipt = args.receipt.resolve()
    receipt.mkdir(parents=True)
    waves = (0, 3, 4) if args.pilot else tuple(range(len(plan.MINUTES)))
    meta = {"model_requested": args.model, "cli": subprocess.check_output(
        ["codex", "--version"], text=True).strip(), "pilot": args.pilot, "waves": waves,
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
        "sha256": {path.name: sha256(path.read_bytes()).hexdigest()
                   for path in (PLAN_PATH, Path(__file__))},
        "minute_offsets": plan.MINUTES, "started": now()}
    dump(receipt / "manifest.json", meta)
    diary = receipt / "clock.jsonl"
    append(diary, {"event": "frozen", **meta})
    with TemporaryDirectory(prefix="blockify-long-") as temp, ThreadPoolExecutor(max_workers=3) as pool:
        arms = [Arm(name, Path(temp), receipt, args.model) for name in plan.ARMS]
        start = time.monotonic()
        append(diary, {"event": "clock_start", "time": now()})
        for wave in waves:
            target = 0 if args.pilot else 60 * plan.MINUTES[wave]
            time.sleep(max(0, start + target - time.monotonic()))
            append(diary, {"event": "wave_start", "wave": wave, "time": now(),
                           "target_seconds": target, "elapsed_seconds": time.monotonic() - start})
            if wave in plan.MUTATIONS:
                for arm in arms:
                    arm.snapshot(wave, "before_mutation")
                    append(diary, {"event": "mutation", "wave": wave, "arm": arm.name,
                                   "time": now(), **arm.advance(wave)})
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
            append(diary, {"event": "wave_end", "wave": wave, "time": now(),
                           "elapsed_seconds": time.monotonic() - start,
                           "errors": {f"{record['arm']}/{record['stage']}": record["errors"]
                                      for record in records}})
        for arm in arms:
            final = receipt / arm.name
            final.mkdir()
            for slug, text in arm.articles(True).items():
                (final / f"{slug}.md").write_text(text, encoding="utf-8")
        append(diary, {"event": "complete", "time": now(), "elapsed_seconds": time.monotonic() - start})


if __name__ == "__main__":
    main()
