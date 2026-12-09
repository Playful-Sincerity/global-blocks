# Global Blocks benchmarks

The test for a shared passage is what happens **after its authority changes**. A current guide, a signed quotation and an independently owned copy may all start with the same words. The useful outcome is for the guide to follow its source while the other two keep their intended behavior. The [protocol](PROTOCOL.md) gives the controls and the questions each experiment can answer.

## Maintenance across files and active readers

A follow-up used 28 real Black documents and two hypothetical releases to compare bulk editing with 17 live references. Separate 8-, 32- and 128-session replays compare selected-line rereads, revision polling, broadcast and native hook targeting, including the consequences of dropping a task or compacting context. [Measured results, traces and the live-swarm study design](../maintenance_swarm/README.md)

## Continuous use after a source changes

Two persistent GPT-6 Luna sessions worked the same seeded dispatch queue with immediate ticket release. Either could reread the authoritative files in one call. The intervention also delivered an observed-source correction in the next ticket prompt. Both reached the preregistered uncached-input cap on ticket 176, after 56.02 and 55.28 minutes in live turns. Each submitted 175 artifacts. The final interrupted attempt counts in the denominator. A separate four-session experiment below exercises the native hook itself. [Primary protocol](../continuous/PROTOCOL.md) · [Replayed primary scores](../continuous/receipts/primary/score.json)

| On the matched 176 tickets | Ordinary rereads | Rereads + corrections |
| --- | ---: | ---: |
| Exact whole ticket, including all 16 actions and release order | 65 | 70 |
| Submitted tickets with all four policy fields correct | 175/175 | 175/175 |
| Gross input + output tokens | 9,578,319 | 10,790,061 |
| Uncached input tokens | 2,000,117 | 2,000,085 |
| Gross tokens per exact ticket | 147,359 | 154,144 |

The writer with corrections received 15 changed sources, used the right value on all 15, and did so five times without rereading that source. The ordinary reader also used the correct policy on all 15 first tickets after a change. The correction arm used 12.7% more gross tokens on the same queue. One pair cannot establish a general quality or cost improvement. The two-million uncached-input limit explains the similar final uncached totals. Cached input is part of gross input, and billed dollars were unavailable. [Delivery and timing](../continuous/receipts/primary/timing-delivery.json) · [Independent artifact audit](../continuous/receipts/primary/independent-audit.json)

The two original ephemeral sessions could not resume after the cap. Two fresh Luna sessions handled the next tickets under a separately frozen protocol. The ordinary reader worked another 240.327 seconds and the correction reader another 285.718 seconds. Each produced five exact tickets in the 15-ticket common prefix. This brought active time per condition to just over one hour across two participants. The primary table and figure use only the original pair. [Continuation design](../continuous/CONTINUATION.md) · [Continuation replay](../continuous/receipts/continuation/score.json)

![Cumulative exact tickets and uncached input across 176 matched work items](continuous-tickets.png)

## Source suggestions during authoring

In the scheduled 61-minute authoring trial, the source changed at minutes 24 and 51. Each time, **zero of three tracked passages updated automatically in each of the three workflows**. The two writers who could make live references had left those passages as prose. All three workflows recovered the correct times during ordinary maintenance, and all 28 final factual sections in each workflow contained the correct value. Exact-line results were 13, 28 and 6 of 28 respectively, because many otherwise correct passages added owner or scope information. Across the schedule, 33 model turns occupied 72 seconds of parallel wave time. The continuous queue trial separately measures a full hour in live model turns. [Scheduled trial, model usage and offline replay](../longitudinal/RESULTS.md)

In two compressed cohorts, all six Luna writers had the same live, pin and local options from their first turn. Each performed eight writing tasks and three maintenance audits. The two writers without hints and the two with one retrospective review each finished at 29/29 exact factual sections with correct authority. The two quiet-hint writers finished at 26/29 and 29/29. An independent inspection of the three exact failures found **one stale time** and **two correct values accompanied by extra prose**. All six preserved the existing historical pin, kept the declined print passage literal and authored a v1 pin for the meeting minutes. The two quiet-hint writers proposed the shared Friday rule for review, while the other four kept it local. These are six trajectories on one synthetic project with an explicit editor contract, not six independent deployments. [Equal-options protocol and receipts](../longitudinal/MATCHED-RESULTS.md)

In a separate three-writer trial an available source’s ID and precise wording were absent from every initial packet. All arms could search for it. Two writers searched before the first edit and linked it. The third initially kept local text and found the source in a later review. After that repair, all three followed the second change. The side chat’s previously declined passage stayed independent in every arm. [Initially unseen source](../longitudinal/HIDDEN-RESULTS.md)

## Independent agent sessions

One real Luna writer and three isolated Luna reader sessions shared one store. The writer chose a new literal and committed it as revision two. The same neutral wake request went to each reader. Both live consumers used the new value and the pinned reader kept revision one. All three independently owned route values stayed unchanged. The receiving prompts contained no new code. Separate receipts establish the source commit, distinct session identities, emitted or quiet hook events and actual file contents. This validates a small live group. The larger routing experiment below uses synthetic clients. [Four-agent receipt and scope](../active_delivery/README.md)

## Publication and ordinary reads

![Median publication plus read latency across three corpus sizes and three reopen patterns](mounted-latency.png)

In the original single-container run with 1,024 documents, 768 followed the source. The ordinary-files publisher already knew exactly which 768 to rewrite. Every read was checked against its predetermined expected bytes. The Linux FUSE comparison verified 8,178 reads; the separate exploratory run checked the same number. These are three paired rounds per cell with warm processes on one Docker Linux host. Whiskers span the three observations. The ordinary-files curve shown is from the original run.

| Change one source, then open | Ordinary files, original run | Linux FUSE, original | Ordinary files, exploratory run | Linux FUSE, reusable reader |
| --- | ---: | ---: | ---: | ---: |
| 1 of 1,024 | 25.79 ms | 6.44 ms | 25.47 ms | 6.32 ms |
| 16 of 1,024 | 25.48 ms | 9.09 ms | 24.84 ms | 5.49 ms |
| All 1,024 | 29.88 ms | 598.23 ms | 31.05 ms | 293.23 ms |

The experimental reader reuses a read-only SQLite connection and keeps at most the last rendered result. It checks for a replacement database and a changed SQLite data version on each lookup. It passed the ordinary-read, grep, copy and held-descriptor smoke checks. The trial changed both connection reuse and projection caching together. Full scans remained slower than reading materialized ordinary files. The ordinary control has per-file replacement and no shared revision history. The block store retains revision and conditional-save receipts. [Original observations](mounted-linux.json) · [Exploratory observations](reused-linux.json) · [Runner](mounted.py)

## Sixty-four revisions with retained history

A second comparison used Git on macOS. There were 96 documents, 72 live placements and 63 changes after the initial revision. Every configuration produced all 96 expected documents and preserved all 64 source values. Document layouts stayed fixed. The Git layout control reads one source and a layout manifest explicitly when rendering. Git files uses checked-in materialized Markdown. SQLite uses the portable Store API and persists its editing bases.

| Configuration | Total of 63 publications | Final render/read of 96 | Logical bytes after compaction |
| --- | ---: | ---: | ---: |
| Git with materialized files | 6.32 s | 1.59 ms | 767,928 |
| Git with a source and layout | 1.24 s | 0.08 ms | 84,819 |
| SQLite block store | 0.061 s | 8.17 ms | 110,592 |

Git publication includes starting the CLI and writing a commit. SQLite publication runs in the same process. The normalized Git control had the smallest final storage and fastest batch render. It loaded the source and manifest once per batch. The SQLite API opened each document independently. Totals include worktree files and Git metadata or the SQLite store. These are logical bytes, not filesystem block allocation. The pilot used foreground Git packing to measure completed work. Its first attempt allowed background packing, so the measurement was repeated; the intervening no-prune experiment is also retained. [Raw observations and object counts](history-macos.json) · [No-prune comparison](history-macos-no-prune.json) · [Runner](history.py)

## Existing-source lookup at 100,000 heads

A fresh eight-passage write hook returned its review in 4.38 s within the configured five-second deadline. A prebuilt frozen index returned the same candidates and risk metadata for those eight passages in 2.1 ms of combined lookup time, excluding the 1.58 s build and subprocess startup. The index used 81.3 MB. One deliberately disjoint-vocabulary paraphrase remained undiscovered in both arms. The fixture has selective query terms and a synthetic distribution of distractors. [Three catalog sizes and hook deadline trials](lookup-macos.json)

In a separate experiment, SQLite triggers recorded changed source IDs. A lookup considered current heads for dirty IDs alongside indexed candidates. This preserved the full-scan answer immediately after an edit and insertion, after a rolled-back refresh, and with 1,000 unindexed source changes. Refreshing two source entries took 1.4 ms; refreshing 1,000 took 125 ms. Building the index increased the 100,000-head store from 22.7 MB to 121.8 MB and took 7.12 s. This remains a research implementation. The default pre-write hook still uses the full scan. [Freshness and rollback receipts](incremental-macos.json)

## When identical words have different owners

The two-depot, historical quotation, fictional dialogue, local exception and provisional shared-source cases came from Wisdom’s Blockify side conversation. A Jev decision probe held the wording constant and varied the editorial record. With that record it selected eight of nine intended actions, including different choices for independent depot authority and delegated regional authority. On the independently chosen provisional date it abstained where the gold action was to keep local prose. No wrong live link was proposed. All nine projected documents had the intended bytes at the start and after both source changes. With ownership and intent withheld, it abstained on all nine. This small explicit set tests the usefulness of evidence in a suggestion, with no automatic authority to link documents. [Full replay](authority-replay.json) · [Masked replay](authority-masked-replay.json) · [TypeSafe Choice documentation](https://docs.typesafe.ai/primitives/choice)

## Catching up after disconnection

A synthetic authority on a network-disabled Linux container's loopback interface supplied the same records to both transports. At 64 missed revisions and 20 ms of configured delay per request, the existing predecessor walk made 64 HTTP requests and took a median 1.65 s. A batch route using the same per-revision validator made one request and took 83 ms. All revisions verified. The clean download remained readable and eligible to refresh; the independently edited UTF-8/CRLF download retained its exact bytes and entered review. When a request failed partway through the walk, the receiver kept verified revision 4, retried through 9 and preserved the dirty file. The batch route is an experimental transport with no authentication or public service. [Raw receipts](reconnect-linux.json) · [Runner](reconnect.py)

## Active agent delivery and scale

An ordinary native Codex `cat` of an explicitly registered connected Markdown export enrolled the revisions actually returned. A publisher advanced the live source. On a subsequent tool event, and again after resume, the receiving agent wrote the new value. The stale control wrote its original value both times. An additional mixed live/pin trial preserved the historical quotation. A distinct later read of old live bytes, after acknowledgment, now produces a warning without rewinding the observation. Replaying the same event does not duplicate it. A real compaction trial preserved the subscription; the harness did not expose the contents of its compressed context. This opt-in bridge cannot infer every fact currently in the model’s context. [Native integration](../active_delivery/README.md)

Synthetic API tests covered 250,000 subscriptions across 5,000 sessions, and a separate case put 100,000 observations in one session. In a paired contention experiment eight pollers competed with a publisher. Publisher lock wait at p95 was 91.6 ms using the original writer-admitting poll and 0.128 ms with a read-only precheck. Quiet-call median increased in the precheck arm and its acknowledgement tail was higher. A later production implementation also covers reads that reintroduced stale text and avoids schema writes in an initialized hook subprocess. Its separate eight-poller rerun recorded 0.138 ms publisher p95, 808/808 recipient acknowledgments, zero writer errors, and 25.65 ms p95 for a quiet check of one 100,000-observation session. The scale clients simulate subscriptions; the native runs establish delivery to actual models. [Routing, polls and distributions](../correction_scale/README.md) · [Paired lock experiment](../correction_scale/read-gate.md) · [Integrated adapter receipt](production-polls/stress-summary.json)

### What if the agent never acknowledges?

In 96 simulated hook boundaries, one unacknowledged small revision emitted 96 notices totaling 20,160 tokenizer units. A diagnostic backoff sent 15 notices totaling 3,240, while preserving the unacknowledged state. With 128 pending revisions and immediate acknowledgments, all 128 were acknowledged in 32 boundaries. If the reader never acknowledged, only the first four revisions appeared; the other 124 waited. Backoff alone did not resolve this. For a synthetic reader that acknowledged only after four exposures, backoff reduced acknowledged revisions at boundary 96 from 96 to 48. This motivates independent tests for fair batching and retry pacing. The prototype continues to retry until acknowledgment. These counts use the emitted text and o200k_base. They exclude provider prompt history, the cost of acknowledgment commands and actual billing. [Raw per-boundary results](retry-volume.json) · [Driver](retries.py)

An exploratory explicit page cursor let a diagnostic client reach all 128 pending revisions even when nothing was acknowledged; the default hook still starts at the same first page. With acknowledgment arriving three boundaries after first exposure, the rotating client drained all 128 in 35 boundaries; the default drained 96 in 96. A synthetic reader that waited for four *exposures* before acknowledging saw all 128 under rotation but acknowledged zero by boundary 96. The sample supports separate controls for breadth and retries, with the reader's actual acknowledgment behavior measured before choosing a default. An initial diagnostic processed delayed acknowledgments only on revisiting a page. The retained rerun processes them at their scheduled boundary regardless of page. [Paired paging results](retry-paging.json)

When a simulated reader permanently ignored its first four sources and would immediately acknowledge every other source, the default acknowledged **0 of the remaining 124** in 96 boundaries. Continuous rotation reached and cleared **124/124**. Rotating every fourth boundary cleared **92/124**. That mixed schedule also matched the default's 96 acknowledgments when the reader needed four exposures; continuous rotation achieved zero in that condition. All three schedules cleared 128 immediate acknowledgments in 32 boundaries. The first four are deliberately left pending throughout the ignored-prefix case. The practical decision is how to spend the four available slots on previously unseen changes and retries. [Preregistered design](PROTOCOL.md#persistent-unacknowledged-prefix-and-bounded-rotation) · [Per-boundary evidence](retry-ignored.json)

## Timing actual human review

For a local reviewer, run `python -m portable.research.benchmark.human_review 0 review-0.jsonl` from a terminal. Use a new output path and the next assignment number for each consenting new reviewer. In each block of three assignments the ordering is identical. Conditions give no suggestions, optional inline suggestions, or suggestions during the second review. All three receive the same evidence, options and second pass. Breaks between cards are untimed. The local receipt records time from presentation to choice, decisions and projected outcomes. A controller smoke test used a disposable terminal transcript; no human review-time observations have been collected. This instrument measures editorial decision time, not all manual maintenance work.

## Reproduction

Run from the repository root. All stores and Git repositories used by these commands are disposable. Save new output to a fresh path to preserve the provided receipts.

```sh
python -B -m portable.research.benchmark.history
python -B -m portable.research.benchmark.lookup_scale
python -B -m portable.research.benchmark.incremental
python -B -m portable.research.benchmark.authority score portable/research/benchmark/jev-full.json
docker build -f portable/linux/Dockerfile -t global-blocks-benchmark .
docker run --rm --network none --cap-drop ALL --cap-add SYS_ADMIN --device /dev/fuse global-blocks-benchmark python3 -m portable.research.benchmark.mounted
docker run --rm --network none --cap-drop ALL --cap-add SYS_ADMIN --device /dev/fuse global-blocks-benchmark python3 -m portable.research.benchmark.mounted --reader reused
```
