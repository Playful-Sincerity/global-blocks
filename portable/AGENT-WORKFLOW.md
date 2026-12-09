# Authoring with Global Blocks

When a passage expresses a fact that may change, ask who owns the answer and which documents should change together. Search for an existing source before creating one. Similar wording can refer to a different person, date, project or obligation. A historical statement can reference an exact revision. Independent prose can stay local.

**Before writing.** The opt-in hook reviews proposed Markdown from a Write or Edit event. It searches local source heads for up to eight distinct prose lines, skipping fenced examples and existing connected occurrences. It shows up to four candidates per line with ID, revision, readable excerpt and available owner/scope evidence. It recognizes exact text, a small set of equivalent expressions and lexical overlap. A search miss leaves the author free to keep local prose or separately propose a new source.

**After writing.** Scan documents, retrieve plausible source passages and judge whether ownership, meaning, polarity and update intent agree. Offer reuse, pin, create or keep local. Preview each affected occurrence before applying conversions. Record the source, base revision and author of an approved change. An agent that has already consumed the old text needs its own active-context correction.

## Try the hook in one project session

From the source checkout, generate a settings file for the particular store you want to consult:

```sh
python -m portable.agent_hook --settings example/blocks.sqlite > gb-session-settings.json
claude --settings gb-session-settings.json
```

Supply an optional JSON catalog with `--catalog scopes.json` when generating settings. Its `blocks` object maps IDs to owner and scope, and its `documents` object maps absolute document paths to owner and scope. These are matching hints. The generated command embeds local checkout, interpreter and store paths. The optional `--post` flag generates the older post-write reminder.

For a session-bearing proposal, review pauses the first write. Repeat the same proposal to keep it local. To attach a reviewed revision, place the marker and exact source body on the same line, with the body starting immediately after the closing comment. Choose one mode:

```markdown
<!-- gb-use live blk_AAAAAAAAAAAAAAAAAAAAAAAAAA v1 -->The Lantern launch deadline is Thursday at 16:00 UTC.
```

Replace `live` with `pin` for a historical occurrence. A managed save verifies the ID, revision and full body in its transaction, and rejects a stale live selection. A write to an ordinary unmanaged path leaves readable Markdown there. The writable mount currently edits registered documents and requires their editing-base header. Sessionless callers get an advisory. Lookup failures leave ordinary writes available.

**What ran.** The generated Claude-style command was exercised with Write and Edit event payloads. Live Claude testing stopped at expired authentication. Two real Codex sessions exercised a fixture adapter that translates single-file `apply_patch` operations into these events. The agent chose three local passages in its first session and produced valid live and pinned attachments in a focused retry. Replay the recorded bytes without a model call:

```sh
python -m portable.research.prewrite_trial --replay portable/research
```

The Linux writable-mount smoke test also saves those bytes using ordinary file operations and checks fresh reads after the source advances. The trials cover a bounded fixture. General Codex patch translation, native Claude dispatch and author adoption on unprompted tasks remain to be tested.

## Receive a correction after reading a live block

A Codex session can subscribe when it reads the complete connected document through a mapped, verified `cat`. If a separate publisher changes a live source, the next supported tool boundary or prompt can deliver the changed passage with its revision. A pin stays at its earlier revision. Acknowledgment or a newer verified read clears an outstanding offer. Configure this bridge per project with a trusted path map. [Setup and native four-agent demonstration](research/active_delivery/README.md)

Use the authoring hook to choose whether future edits should propagate into a file. Use the correction hook when an agent has already read the earlier revision. A writer can finish both tasks through ordinary document operations. Partial reads, uncovered shell commands and unconfigured sessions have separate coverage limits. [Measurement and known limits](research/benchmark/README.md#active-agent-delivery-and-scale)

## Repeat the bounded writing-agent trial

```sh
python -m portable.agent_trial
python -m portable.agent_trial --result portable/evidence/decision-response.json
```

The first command runs the hook as a subprocess and builds a synthetic model request. The second applies the recorded live model decisions to a new temporary store and verifies actual document contents after the source changes. The visitor guide, signed minutes and independently owned dialogue contain identical initial text. This trial tests behavior when the right source is already offered. The buried-context and retrospective candidate experiments under `portable/research/` address whether the source is found and used under harder conditions.

The earlier Claude plugin also has a pre-write gate aimed at evidence-heavy project memory. Its records report little uptake from its former post-write advisory. The standalone hook leaves the author in control of each attachment. Natural adoption on an existing project remains an open measurement.

## Preview existing documents

```sh
python -m portable.research.blockify_preview example/blocks.sqlite manual.md checklist.md
```

The preview scans only the named Markdown files. It reports line numbers, exact or lexical matches and repeated changeable passages that lack an obvious source. It skips already connected occurrences and sends nothing to a model. The next step for a candidate is to establish the owner, the scope and whether future edits should flow to this occurrence. [Experiment and examples](research/blockify.md).
