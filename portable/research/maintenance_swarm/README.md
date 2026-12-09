# When shared facts change during work

We tested the same distinction at two levels. A real repository supplied the passages. Scripted sessions exercised the prototype Codex hook while they were working from different revisions. The earlier four-Luna native trial supplies separate evidence that a model can receive a correction and use it at its next wake. [Frozen design](PROTOCOL.md) · [Prior native model trial](../active_delivery/README.md)

## Swarm coordination

At 128 sessions there were 192 live decisions over 592 wake events. Two sources of unnecessary work were deliberately present. Most readers had independent tasks or pinned text, and 16 readers had genuinely read the source but dropped the task. Sleeping readers were allowed to catch up directly to the latest revision. Every policy could retain state between wakes.

| Policy | Stale live decisions | Full or selected source reads | Revision checks / adapter polls | Useful / irrelevant revision notices | Response or notice bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reuse cached facts | 160 | 0 | 0 | 0 / 0 | 0 |
| Reread whole guide on use | 0 | 192 | 0 | 0 / 0 | 3,730,464 |
| Search just the governing line on use | 0 | 192 | 0 | 0 / 0 | 11,040 |
| Check source revision on use, fetch when changed | 0 | 80 | 192 | 80 / 0 | 3,520 |
| Broadcast latest value at next wake | 0 | — | 0 | 80 / 160 | 9,968 |
| Native adapter targeting prior verified reads | 0 | — | 592 | 80 / 64 | 102,752 |

Every one of the 80 needed revisions arrived on the next eligible wake under targeting. The hook sent 40% fewer notices than the broadcast and excluded all pinned and unrelated sessions. The 64 remaining notices were repeats to readers that had moved on and never acknowledged. The revision-check client knew when it was about to use the source. That knowledge came from the scripted task and a real model would have to remember to check or receive equivalent harness support. Broadcast was allowed to coalesce and cheaply clear its mailbox. These intentionally capable controls matter. At 8 and 32 sessions, the same role mix gave proportional counts. This tests routing, not throughput or 128 actual models.

Byte counts cover incremental reply bodies offered to the client. The adapter includes explanation, metadata and an acknowledgment command. Broadcast and revision polling use a compact ID, revision and value, and their byte totals exclude infrastructure envelopes. Using that same compact representation for both delivery policies gives 5,984 bytes of targeted offers and 9,968 broadcast bytes. Applying it to the existing hook would require an implementation and a comprehension test. Initial reads, request headers, store lookup cost, acknowledgments, prompt caching and billed tokens are outside this metric. [Per-policy measurements](swarm-result.json) · [Per-wake decisions](swarm-trace.json.gz)

### What counts as in context?

In a separate trial, retaining all prior reads sent one useless notice to a reader that declared its task finished. Suppressing that reader at the hook boundary removed the notice while preserving the three useful updates. Suppressing all compacted sessions also silenced a reader whose summary still held the old value. It acted on stale information at both tested revisions. A reader whose value had genuinely disappeared could reread. The task-close filter is experimental. It acts on an explicit signal in this fixture; it does not discover which facts a model is thinking about. [Lifecycle receipts](lifecycle-result.json)

## Maintaining real project files

The corpus comprises 28 unmodified Markdown documents from [Black 25.1.0](https://github.com/psf/black/tree/8a737e727ac5ab2f1d4cf5876720ed276dc8dc4b). The two downstream release changes were hypothetical. We raised the line-length default from 88 to 99 to 110. The current CLI guide, editor guide, style guide and tool configurations should follow it. An explicit sample configuration should keep 88. The historical file-length experiment must remain attributed to 88. Two derived values, a percentage and the base for a linter's 10% allowance, also needed attention.

Both approaches searched 21 candidate lines initially and retained the reviewed scope. Ordinary files used a reusable bulk-edit command. Blocks linked 17 occurrences across four files, published one canonical value each release, and still required separate prose or calculation edits in two documents. The bulk command edited four files each release. Both produced all 28 expected documents byte for byte at setup, release one and release two. Each release presented the same four changed documents for review. The direct live references worked, but there was no observed payback by the second change.

| Cumulative median machine time | At setup | After first release | After second release |
| --- | ---: | ---: | ---: |
| Bulk-edit ordinary files | 6.18 ms | 7.59 ms | 8.88 ms |
| Managed block documents | 11.81 ms | 15.60 ms | 20.28 ms |

Eight runs per arm, alternating order. Includes candidate search, attachment/setup, saves and checking every projected file. Common source extraction took 288 ms once. The local SQLite store rendered the managed view, and conventional files were read from disk. This comparison used a warm machine and the core API. Filesystem callback overhead and commercial human labor are outside it.

The maintainer's repeated initial scope inspection was observed for approximately six seconds after corpus scouting. Matched release diffs shared 5.032 and 4.462 seconds of timed Codex review, and reviewing the 17 block attachments added 11.855 seconds. Charging the shared review to each arm gives about 15.5 seconds on the ordinary path and 27.4 on the managed path before machine costs. The intervals include tool turnaround and an unblinded maintainer familiar with the repository. Corpus selection, oracle design and programming each workflow preceded these intervals. They are neither novice onboarding nor a controlled human study. [Raw timings and release hashes](maintenance-result.json) · [Reviewer decisions](editor-review.json)

## Next live swarm experiment

The primary question is how often a **real worker acts on stale information before discovering a change**. Give independent groups the same working repository, let them read normally, and change a source at unpredictable tool boundaries. Keep ordinary search, diff, and batch-read tools available to everyone. Permit normal coordination and count those messages. Randomize entire groups to ordinary tools, compact broadcast, source-revision checks, or targeted corrections. Give all groups the same source ID, revision and short body format in advisory messages. Keep a second comparison for today's verbose format.

Start with matched groups of eight workers. Seed a current reader, an idle reader returning after both changes, a pin, a dropped task, a retained stale summary, an independent owner with the same text, and other contributors. Give each a real downstream artifact to write. Score its **first affected saved action before audit**, its final bytes, wrong-owner updates, unnecessary interruptions, manual coordination, rereads, recovery time and total provider-reported usage. Record actual delivered tool bytes, wake, message, acknowledgment and applied edit as separate events. Add a no-change group to estimate distraction. Vary change frequency and the share of readers actually affected. Replicate across independent groups and report by group; repeated turns of one worker are correlated.

Advance automatic delivery if it prevents stale actions compared with ordinary tools and compact revision checks while imposing fewer irrelevant interventions than broadcast. A tie on correctness with higher cost favors opt-in delivery for higher-consequence work. The new multi-group model trial has not run; the present 8/32/128 measurements use deterministic clients.

## Reproduce

From the repository root, use a local Git clone of psf/black containing commit `8a737e727ac5ab2f1d4cf5876720ed276dc8dc4b`. The source is read from Git objects, regardless of the checked-out branch. The study makes no changes to that repository.

```sh
python3 -B -m portable.research.maintenance_swarm.maintenance /path/to/black
python3 -B -m portable.research.maintenance_swarm.swarm /path/to/black
python3 -B -m portable.research.maintenance_swarm.lifecycle
python3 -B -m portable.research.maintenance_swarm.verify
python3 -B -m portable.research.maintenance_swarm.review /path/to/black /tmp/new-review.json
```
