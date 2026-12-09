# Active-context corrections in native Codex

This opt-in prototype associates a session with the live block revisions its
tool output actually contained. The SQLite observation key is `(session, block_id)`.
At the next supported boundary the adapter joins only that session's observations
to current heads. It offers up to four corrections per boundary, preferring bodies
that fit the correction budget. An offer retains its token until acknowledged,
superseded by a newer offer, or covered by a newer complete read. A save alone,
including a reader's own save, leaves the observation unchanged. Base revisions
remain monotone under replay.

## Configure for a single project

Supply a trusted JSON object mapping canonical absolute paths to Store document
IDs, for example `{"/fixture/brief.md":"brief.md"}`. Generate a hook configuration
with the same Python interpreter you use for the adapter.

```sh
python3 portable/active_codex.py settings /fixture/store.sqlite --paths /fixture/paths.json
```

Register it only in the intended trusted project or invocation. On the tested
POSIX Codex CLI, the bridge accepts native `Bash` results for an exact single
`cat /fixture/brief.md` command and its framed reader. It checks for pending
corrections at `UserPromptSubmit` and after native `Bash` and `apply_patch` calls.
The trial uses instrumented per-invocation hooks. The subprocess integration test
also invokes the generated production hook commands directly.

```sh
python3 portable/active_codex.py read /fixture/store.sqlite -- brief.md
```

The ordinary reader checks the entire delivered text against the mapped Store
document. It renders live occurrences at the archived revisions in that output.
An intervening head change remains compatible with recognizing old delivered
bytes. An intervening document structure change can cause the read to be rejected.
Pipes, unmatched commands, symlink aliases, surrounding prose loss, altered
envelopes and native truncation never advance the ledger. A pure pin never enrolls
its block. A hook emission leaves the revision pending until the model runs the
explicit acknowledgment command or a newer full read arrives. The acknowledgment
is a protocol signal. Artifact comparison independently checks application.

Reads are bounded at 32 KiB. Bodies above 1,500 UTF-8 bytes produce a bounded reread
notice with no token for that body. Closing such a notice still requires a complete
accepted read, so an oversized document can remain pending. The bridge covers
connected UTF-8 Markdown matching the Store serializer. Its observation boundary
is the native tool text surfaced by Codex PostToolUse. Structured tool outputs,
arbitrary shell commands and app reads are outside this bridge.

## Run and inspect the receipts

From the repository root, with an authenticated compatible Codex CLI:

```sh
python3 -B portable/research/active_delivery/trial.py run portable/research/active_delivery/native-cat.json
python3 -B portable/research/active_delivery/trial.py run portable/research/active_delivery/native-frame.json --reader frame
python3 -B portable/research/active_delivery/scale.py portable/research/active_delivery/scale.json
python3 -B -m unittest discover -s portable -t .
```

The ordinary `cat` trial uses real native tool calls on exported connected
Markdown. No Global Blocks mount was available to this Codex host. The publisher
runs as a separate process, commits through the normal SQLite Store save, and
refreshes the fixture files. The reader has no direct message path from the
publisher. The fixture prompts contain no launch codes. The stale control uses
the same prompts and source updates with correction emission disabled.

| Reader arm | First file | After external v2 | After resume with external v3 |
| --- | --- | --- | --- |
| Corrections enabled | `honey-ibis-402` | `violet-lynx-753` | `silver-tern-816` |
| Stale control | `honey-ibis-402` | `honey-ibis-402` | `honey-ibis-402` |

The ordinary read matched the full exported bytes by SHA-256 in both arms. The
same correction reappeared after the next patch before its explicit acknowledgment.
The acknowledged Bash completion was quiet. Native truncation and a complete pin
came through the harness and stayed out of the observed set. The unit suite checks
replay, a head change racing an observation, same-session saves, cross-session
acknowledgment, oversized corrections and misleading shell reads.

The fixture uses Codex CLI `0.174.0-alpha.17` and GPT-6.2 Sol. Two arms provide a
bounded demonstration. Claude CLI auth was unavailable. Context compaction,
cross-host delivery, and mounted ordinary reads remain unverified. Nothing is
installed globally.

The scale receipt describes warm single-process API calls on the real SQLite
mechanism. It excludes hook startup, publisher work, model inference and provider
billing. Treat the 12 request samples per workload as local timings.

## Follow-up on stale rereads and compaction

The original adapter treated both an exact replay and a separate stale v1 read
as quiet after an acknowledgment of v2. The follow-up uses Codex's native
`tool_use_id` to distinguish them. It stores the IDs of accepted live reads
per session and keeps a reintroduction warning alongside the monotone revision
receipt. A new stale read invalidates the earlier offer token. Until an
acknowledgment or a newer accepted read closes the warning, later supported
boundaries retry it. A repeated delivery of an already processed tool-use ID
does not create another warning. A harness event with no tool-use ID still
supports the monotone read observation, and cannot safely raise a fresh
reintroduction warning. IDs from before this change were never recorded.

```sh
python3 -B portable/research/active_delivery/adversarial.py run portable/research/active_delivery/native-adversarial.json
python3 -B portable/research/active_delivery/compact_probe.py portable/research/active_delivery/native-compaction.json
```

The mixed pin/live trial used an ordinary connected export with a live v1
occurrence and a v1 pin of the same block. A separate publisher advanced the
Store while leaving the export at v1. Codex wrote v1|v1 before the update,
v2|v1 after correction, and v2|v1 after a second ordinary `cat` with identical
stdout and a different native tool-use ID. Replaying each exact event after
acknowledgment stayed quiet. Both acknowledgments left the canonical receipt
at v2.

The compaction trial forced native `thread/compact/start` on an existing CLI
session through the local app server. The completed turn recorded replacement
history, and the original full tool output and both occurrence tokens were
absent from it. The replacement included an opaque compaction item, so this
evidence does not establish which facts were retained inside it. The adapter
kept the session's durable subscription. After a later publisher save, the
next native prompt received a correction and the model wrote the updated live
value and original pin without a reread. This was one manual compaction case.
There is no automatic observation eviction or model-context membership test.
The scale receipt covers the earlier implementation.

## Native Luna writer and independent readers

```sh
python3 -B portable/research/active_delivery/multi_luna.py run portable/research/active_delivery/native-multi-luna.json
```

The runner loads the integrated adapter at
`35bae80a235403ee43348e572110bb6b18486114` and verifies the exact adapter,
bridge and Store file hashes. Four native Codex sessions use `gpt-6-luna`
and separate fixture working directories. Two readers have live occurrences of
one shared source. The third reader has a v1 pin of that source. All three have
separate independent route blocks and make their ordinary `cat` reads before
the writer runs.

The writer invents a new value. A fixture-only grant and native PreToolUse check
authorize a single Store edit to the shared source. The publisher records the
writer session, tool-use ID, Store save request, revision and body digest. The
writer's deliberate attempt to read a peer's synthetic native transcript must
be denied before execution. Reader tool allowlists restrict reads to their own
assigned files and to the first turn. The test exercises the per-invocation
hook boundary under one local OS user.

Every reader resumes with the same neutral prompt. The runner supplies the
writer's chosen value only through the resulting Store revision and native
correction hook. The receipt includes native session IDs, tool traces, raw
artifact bytes as hex, and same-host monotonic ordering for initial read,
publication and wake. The assertions require both live corrections, a quiet
pinned scope, preserved independent route values and quiet live acknowledgments.
The earlier receipts cover single-reader and compaction boundaries. This
fixture covers native local sessions sharing one Store.
