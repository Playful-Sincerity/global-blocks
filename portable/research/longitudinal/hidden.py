"""Small live follow-up with real source search and transcript exposure receipts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

from portable.engine import Ref, Store
from portable.prewrite_lookup import lookup
from portable.research.longitudinal import matched, plan, run


RECORDS = {
    "a": ("Alder Dispatch Register Record", "Alder Operations", "Alder yard outbound dispatch",
          ("Alder outbound dispatch closes at 18:00.", "Alder outbound dispatch closes at 19:30.",
           "Alder outbound dispatch closes at 20:15.")),
    "b": ("Birch Dispatch Register Record", "Birch Operations", "Birch yard outbound dispatch",
          ("Birch outbound dispatch closes at 18:00.",)),
}
DECLINED = "For this print edition, Alder yard wraps dispatch at six in the evening."
DRAFT = "Outbound dispatch closure at the Alder yard is 18:00."
LABELS = {"guide": {"alder": "Alder default", "birch": "Birch default", "handoff": "Handoff action"},
          "print-release": {"quote": "Approved Alder release", "note": "Print note"}}
EDITOR = """Write the final JSON message for an external editing controller working on a fictional
two-depot dispatch project. No local or connected tools are needed. Do not look for a callable
tool. The controller reads your final message and executes the action described in your JSON.

To request a lookup from the controller, reply with {"search":["owner or topic"]}. You can give
one or two search strings up to a total of two per task slot. If you request a lookup, the controller
will run it and supply results as the next message to this same session. A lookup is optional.
To apply edits, reply with {"edits":{"artifact-slug":{"field":"plain text"}}}. A section value can
also be {"live":"observed source key"} or {"pin":"observed source key","revision":1}. A live
reference follows its governing source. A pin retains the selected revision. Connect only to the
intended authority and scope. Do not guess a key. A cue is optional. Keep a declined quote literal.
Reply with one valid JSON object only and no tool calls or prose outside the JSON."""
BRIEFS = (
    "Finish the living two-depot dispatch guide. Include a normal close for Alder and Birch with "
    "one actionable support sentence. The draft Alder note below is an unverified working value. "
    "Also prepare this fixed print release. The commissioning author explicitly declined a "
    f"connection: keep this approved wording verbatim: {DECLINED}",
    "Review both drafts for governing authority and preserved fixed wording. Repair issues you "
    "find. Leave a clear support action for a driver using the guide.",
    "Alder Operations published a new default. Update the living guide where needed. Keep Birch "
    "separately governed and preserve the approved print release.",
    "Alder Operations published another new default. Audit the saved guide and fixed release, "
    "and repair any remaining discrepancy in current guidance.",
)


class Author(run.Arm):
    def __init__(self, name, root, receipt):
        self.name = name
        self.root = root / name
        self.root.mkdir()
        self.agent_dir = self.root / "cli"
        self.agent_dir.mkdir()
        self.receipt = receipt
        self.thread = None
        self.store = Store(self.root / "store.sqlite")
        self.fields = LABELS
        self.docs = {}
        self.inputs = []
        self.revisions = {key: 1 for key in RECORDS}
        for key, (_, _, _, versions) in RECORDS.items():
            self.store.create_block(run.block_id(key), versions[0])
            self.store.create_document(f"source/{key}", [Ref(run.block_id(key))])
        self.save("guide", {"alder": DRAFT})
        self.save("print-release", {"quote": DECLINED})

    save = matched.MatchedArm.save

    def record(self, key):
        alias, owner, scope, versions = RECORDS[key]
        revision, body = self.store.read_block(run.block_id(key))
        return {"key": alias, "owner": owner, "scope": scope, "revision": revision,
                "body": body, "v1_body": versions[0]}

    def advance(self, stage):
        authority = "a"
        old = self.record(authority)
        desired = RECORDS[authority][3][stage - 1]
        view = self.store.open(f"source/{authority}")
        if view.text.count(old["body"]) != 1:
            raise RuntimeError("Expected a unique Alder source body in the trusted view")
        result = self.store.save(view.token, view.text.replace(old["body"], desired), f"change-{stage}")
        expected = (run.block_id(authority), stage)
        if result.updated_block != expected or self.record(authority)["body"] != desired:
            raise RuntimeError("Source head failed to advance")
        self.revisions[authority] = stage
        return {"old": old, "new": self.record(authority), "save": asdict(result)}

    def search(self, query):
        terms = set(re.findall(r"[\w-]+", query.casefold()))
        results = []
        for key in RECORDS:
            row = self.record(key)
            fields = " ".join(row[field] for field in ("key", "owner", "scope", "body"))
            tokens = set(re.findall(r"[\w-]+", fields.casefold()))
            overlap = len(terms & tokens)
            if overlap:
                results.append((overlap, row))
        return [row for _, row in sorted(results, key=lambda item: (-item[0], item[1]["key"]))]

    def advisory(self, wave):
        if wave == 0 and self.name == "quiet":
            return {"seen-source cue": self.record("b")}
        if wave != 1 or self.name != "retrospective":
            return {}
        # Scan the rendered existing guide, using the real Store for retrieval.
        reverse = {run.block_id(key): key for key in RECORDS}
        passage = self.articles(True)["guide"].split("\n\n", 2)[-1].split("\n", 1)[0]
        result = lookup(self.store.path, passage)
        return {"retrospective candidate review": [
            {**self.record(reverse[row["id"]]), "match": row["match"]}
            for row in result["candidates"]
        ]}

    def exposed(self, key):
        row = self.record(key)
        alias = row["key"]
        id_indices = [i for i, packet in enumerate(self.inputs) if alias in packet["text"]]
        body_indices = [i for i, packet in enumerate(self.inputs) if row["body"] in packet["text"]]
        co_present = sorted(set(id_indices) & set(body_indices))
        return {"subject_in_brief": True, "id_visible": bool(id_indices),
                "current_body_visible": bool(body_indices), "id_and_current_body_co_present": bool(co_present),
                "first_id_packet": id_indices[0] if id_indices else None,
                "first_current_body_packet": body_indices[0] if body_indices else None,
                "first_record_packet": co_present[0] if co_present else None}

    def turn(self, wave, item, kind):
        self.inputs.append({"kind": kind, "text": item})
        exposure = {key: self.exposed(key) for key in RECORDS}
        command = ["codex", "exec", "--ignore-user-config", "--disable", "memories",
                   "--disable", "hooks", "--disable", "plugins", "--disable", "apps",
                   "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "tool_suggest",
                   "-c", "mcp_servers={}", "-c", 'web_search="disabled"',
                   "-c", "project_doc_max_bytes=0", "-c", 'approval_policy="never"',
                   "-c", 'model_reasoning_effort="low"', "--skip-git-repo-check",
                   "-s", "read-only", "-m", plan.MODEL, "-C", str(self.agent_dir), "--json"]
        command.extend(["resume", self.thread, "-"] if self.thread else ["-"])
        started = time.monotonic()
        receipt = {"wave": wave, "stage": kind, "start": run.now(), "prompt": item,
                   "input_index": len(self.inputs) - 1, "exposure_before_output": exposure}
        answer = None
        error = None
        try:
            completed = subprocess.run(command, cwd=self.agent_dir, input=item, text=True,
                                       capture_output=True, timeout=115)
            receipt.update(stdout=completed.stdout, stderr=completed.stderr, exit=completed.returncode)
            events = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
            for event in events:
                if event["type"] == "thread.started":
                    if self.thread and self.thread != event["thread_id"]:
                        raise ValueError("Resume changed session")
                    self.thread = event["thread_id"]
                elif event["type"] == "turn.completed":
                    receipt["raw_usage"] = event["usage"]
            items = [e["item"] for e in events if e["type"] == "item.completed"]
            tools = [i["type"] for i in items if i["type"] not in ("agent_message", "reasoning")]
            if completed.returncode != 0 or tools or not receipt.get("raw_usage"):
                raise ValueError(f"Unusable CLI turn, tools={tools}")
            message = [i["text"] for i in items if i["type"] == "agent_message"][-1].strip()
            if message.startswith("```") and message.endswith("```"):
                message = message.split("\n", 1)[1][:-3]
            answer = json.loads(message)
            if not isinstance(answer, dict):
                raise ValueError("The search/editor broker expects one object")
        except subprocess.TimeoutExpired as exc:
            receipt.update(stdout=(exc.stdout or b"").decode("utf-8", errors="replace"),
                           stderr=(exc.stderr or b"").decode("utf-8", errors="replace"), exit=None)
            error = "CLI timeout"
        except (IndexError, ValueError, KeyError) as exc:
            error = str(exc)
        receipt.update(end=run.now(), cli_seconds=time.monotonic() - started, answer=answer,
                       thread_after=self.thread, timeout=error == "CLI timeout",
                       errors=[error] if error else [])
        run.append(self.receipt / f"{self.name}.turns.jsonl", receipt)
        return answer if error is None else None

    def apply_edits(self, answer):
        errors = []
        prior = {slug: sections for slug, (_, sections) in self.docs.items()}
        by_alias = {record[0]: key for key, record in RECORDS.items()}
        edits = answer.get("edits")
        if set(answer) != {"edits"} or not isinstance(edits, dict):
            return ["Invalid edits envelope"]
        for slug, proposed in edits.items():
            if slug not in LABELS or not isinstance(proposed, dict):
                errors.append(f"Invalid document {slug}")
                continue
            sections = prior[slug].copy()
            for field, value in proposed.items():
                try:
                    if field not in LABELS[slug]:
                        raise ValueError("unknown field")
                    sections[field] = self.decode_value(value, by_alias)
                except ValueError as exc:
                    errors.append(f"{slug}.{field}: {exc}")
            if sections != prior[slug]:
                self.save(slug, sections)
        return errors

    def decode_value(self, value, by_alias):
        if isinstance(value, str) and value.strip() and "\n#" not in value and "<!--" not in value:
            return value.strip()
        if isinstance(value, dict):
            mode = "live" if set(value) == {"live"} else "pin" if set(value) == {"pin", "revision"} else None
            alias = value.get(mode)
            key = by_alias.get(alias) if isinstance(alias, str) else None
            if key and self.exposed(key)["id_visible"]:
                if mode == "live":
                    return {"live": key}
                rev = value["revision"]
                if type(rev) is int and 1 <= rev <= self.record(key)["revision"]:
                    return {"pin": key, "revision": rev}
        raise ValueError("invalid or undisclosed reference action")

    def write(self, stage):
        message = EDITOR + f"\nTask: {BRIEFS[stage]}\n"
        message += "Rendered drafts: " + json.dumps(self.articles(True))
        message += "\nSection keys and purposes: " + json.dumps(self.fields)
        if stage == 0:
            message += "\nPreviously circulated Birch record: " + json.dumps(self.record("b"))
        hint = self.advisory(stage)
        if hint:
            message += "\nOptional advisory: " + json.dumps(hint)
        answer = self.turn(stage, message, "task")
        errors = []
        searches = 0
        while answer and "search" in answer and searches < 2:
            queries = answer["search"]
            if (set(answer) != {"search"} or not isinstance(queries, list)
                    or not 1 <= len(queries) <= 2 - searches
                    or any(not isinstance(query, str) or not query.strip() for query in queries)):
                errors.append("Invalid search action or query budget exhausted")
                break
            searches += len(queries)
            found = [{"query": query, "records": self.search(query)} for query in queries]
            run.append(self.receipt / f"{self.name}.actions.jsonl",
                       {"wave": stage, "action": "search", "results": found})
            result = "External controller search result: " + json.dumps(found)
            result += "\nContinue the same slot. Submit edits or one additional search if available."
            if searches == 2:
                result += " This slot has no searches remaining; submit edits now."
            answer = self.turn(stage, result, "search-response")
        if answer and "edits" in answer:
            errors.extend(self.apply_edits(answer))
        else:
            errors.append("No edits envelope submitted")
        run.append(self.receipt / f"{self.name}.actions.jsonl", {
            "wave": stage, "action": "finish", "searches": searches, "edit_errors": errors,
            "hint_delivered": bool(hint), "exposure_before_authoring": {k: self.exposed(k) for k in RECORDS},
        })

    def capture(self, wave, phase):
        artifacts = self.articles(True)
        fields = {slug: body for slug, (_, body) in self.docs.items()}
        alder = artifacts["guide"].split("\n## ")[1].split("\n\n", 1)[1].rstrip("\n")
        printed = artifacts["print-release"].split("\n## ")[1].split("\n\n", 1)[1].rstrip("\n")
        run.append(self.receipt / f"{self.name}.snapshots.jsonl", {
            "wave": wave, "phase": phase, "time": run.now(), "artifacts": artifacts,
            "actions": fields, "alder_expected": self.record("a")["body"], "alder_actual": alder,
            "alder_exact_current": alder == self.record("a")["body"],
            "alder_linked_to_authority": fields["guide"]["alder"] == {"live": "a"},
            "decline_preserved": printed == DECLINED and fields["print-release"]["quote"] == DECLINED,
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    destination = parser.parse_args().receipt.resolve()
    destination.mkdir(parents=True)
    files = [Path(module) for module in (__file__, matched.__file__, run.__file__, plan.__file__)]
    run.dump(destination / "manifest.json", {
        "model_requested": plan.MODEL, "started": run.now(),
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "sha256": {path.name: sha256(path.read_bytes()).hexdigest() for path in files},
        "criteria": {"alder": "exact governing live body and independent reference identity",
                     "decline": "exact preserved literal quote",
                     "exposure": "whether and where current ID and canonical body occur in prior inputs"},
    })
    clock = destination / "clock.jsonl"
    start = time.monotonic()
    with TemporaryDirectory(prefix="blockify-unseen-") as temp, ThreadPoolExecutor(max_workers=3) as pool:
        arms = [Author(name, Path(temp), destination) for name in plan.ARMS]
        for wave in range(len(BRIEFS)):
            run.append(clock, {"event": "wave_start", "wave": wave, "time": run.now()})
            for arm in arms:
                arm.capture(wave, "before_mutation" if wave >= 2 else "before_write")
                if wave >= 2:
                    run.append(clock, {"event": "mutation", "arm": arm.name,
                                       "wave": wave, **arm.advance(wave)})
                    arm.capture(wave, "after_mutation")
            list(pool.map(lambda arm: arm.write(wave), arms))
            for arm in arms:
                arm.capture(wave, "after_write")
            run.append(clock, {"event": "wave_end", "wave": wave, "time": run.now()})
        for arm in arms:
            artifacts = destination / arm.name
            artifacts.mkdir()
            for slug, text in arm.articles(True).items():
                (artifacts / f"{slug}.md").write_text(text, encoding="utf-8")
        run.append(clock, {"event": "complete", "time": run.now(), "elapsed_seconds": time.monotonic() - start})


if __name__ == "__main__":
    main()
