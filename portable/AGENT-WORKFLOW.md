# Authoring with Global Blocks

When a passage expresses a fact that may change, ask who owns the answer and which documents should change together. Search for an existing source before creating one. Similar wording can refer to a different person, date, project or obligation. A historical statement can reference an exact revision. Independent prose can stay local.

**During writing.** Look up candidates when composing a reusable fact. A writing client can run `python -m portable.agent_hook STORE` on a Write or Edit PostToolUse event. It takes a JSON event on stdin and emits optional additional context. Run the module with the source root on the Python path and supply an absolute local database path. The reminder reads the local database without changing any document. This opt-in prototype matches exact known bodies and a small set of change-related words. In particular, a paraphrase can evade it.

**After writing.** Scan documents, retrieve plausible source passages and judge whether ownership, meaning, polarity and update intent agree. Offer reuse, pin, create or keep local. Preview each affected occurrence before applying conversions. Record the source, base revision and author of an approved change. An agent that has already consumed the old text needs its own active-context correction.

## Try the hook in one project session

From the source checkout, generate a settings file for the particular store you want to consult:

```sh
python -m portable.agent_hook --settings example/blocks.sqlite > gb-session-settings.json
claude --settings gb-session-settings.json
```

The generated command includes the local interpreter, checkout and store paths. Keep it local. The tests invoke that command from an unrelated directory with a real Write event. The model trials use their own controlled inputs. Personal harness settings are untouched by the generator.

## Repeat the bounded writing-agent trial

```sh
python -m portable.agent_trial
python -m portable.agent_trial --result portable/evidence/decision-response.json
```

The first command runs the hook as a subprocess and builds a synthetic model request. The second applies the recorded live model decisions to a new temporary store and verifies actual document contents after the source changes. The visitor guide, signed minutes and independently owned dialogue contain identical initial text. This trial tests behavior when the right source is already offered. The buried-context and retrospective candidate experiments under `portable/research/` address whether the source is found and used under harder conditions.

The earlier Claude plugin also has a pre-write gate aimed at evidence-heavy project memory. Its records report little uptake from its former post-write advisory. This new reminder is opt-in and has no authority to rewrite a file by itself. Installing it in an active harness and measuring natural conversion over time is a separate rollout.

## Preview existing documents

```sh
python -m portable.research.blockify_preview example/blocks.sqlite manual.md checklist.md
```

The preview scans only the named Markdown files. It reports line numbers, exact or lexical matches and repeated changeable passages that lack an obvious source. It skips already connected occurrences and sends nothing to a model. The next step for a candidate is to establish the owner, the scope and whether future edits should flow to this occurrence. [Experiment and examples](research/blockify.md).
