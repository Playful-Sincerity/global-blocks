# Scheduled Blockify authoring comparison

All three workflows depended on manual maintenance for both Alder changes. The writers in the two reference-enabled arms kept the affected passages in prose, even after quiet advisories or the midpoint retrospective scan. The equal-affordance follow-up showed that writers can get immediate propagation without advisory prompts when they choose live links. That distinction matters when interpreting the timed workflows.

## Intervention results

The same three existing Alder sections were inspected on both changes: the legacy sheet, dispatch guide, and training card. The source committed 18:00 → 19:30 at minute 24, then 19:30 → 20:15 at minute 51. Each arrow shows correct passages before mutation → immediately after the save → after scheduled maintenance.

| Workflow | Rev 2, exact /3 | Rev 3, exact /3 | Rev 2, governing time /3 | Rev 3, governing time /3 |
| --- | --- | --- | --- | --- |
| Ordinary | 0 → 0 → 1 | 3 → 0 → 3 | 2 → 0 → 3 | 3 → 0 → 3 |
| Quiet | 2 → 0 → 3 | 3 → 0 → 3 | 2 → 0 → 3 | 3 → 0 → 3 |
| Retrospective | 0 → 0 → 1 | 1 → 0 → 1 | 2 → 0 → 3 | 3 → 0 → 3 |

The governing-time column is an additional reading of the actual rendered passages. The frozen exact-line score counts a canonical line with added context as a miss. The retired 17:00 default in the legacy sheet was the substantive initial defect. The distinct 17:00 Orchard Night exception remained applicable. All arms repaired the three paired Alder fields on both changes and edited the same five Alder fields in the second audit, including the later field brief and partner reply.

The fixed sources of truth also differed by genre and owner. Birch retained its independently governed 18:00 close, the Vale handoff stayed at 16:00, and Alder's original 18:00 survived in historical minutes, fictional dialogue, and the declined print release. The writing agent had a full source catalog from the start, so a field without an optional hint was still searchable from the packet. "Declined" was an instruction from the fictional commissioning author, and delivery of an optional hint is observable only from the prompt. The [initially undisclosed source trial](HIDDEN-RESULTS.md) tests genuine initial absence from the author's packet.

At the midpoint audit, all three models correctly kept the blue-tin observations separate and all three marked the Friday draft as separate when the expected action was to propose it for shared review. The retrospective scan saw the two Friday passages, but differing surrounding prose prevented the exact-repeat heuristic from grouping them. The author made literal fixes and did not adopt references in that audit. The separate matched runs had the Friday repetition surfaced explicitly by the scan but still sometimes misclassified it.

The retrospective writer briefly connected the new FAQ's regional handoff to its correct source in the minute-33 writing slot and converted it to prose in the following audit. The runner enables retrospective connections at the start of minute 33, before that audit's preview. The protocol described activation at the audit. This ordering difference did not give any Alder passage a live connection, but it matters when interpreting the one observed regional connection.

## Completion and cost

The scheduled run elapsed **3,666.361 s** (61 min 6.361 s) from 00:21:13 to 01:22:19 Pacific on 9 December 2026. It completed 8 writing waves and 3 maintenance waves per arm, with 33 observed GPT-6 Luna turns at low effort. No timed attempt was rejected, partial or interrupted. There was 71.621 s inside active wave windows and 3,594.740 s outside them, predominantly scheduled gaps. The maintenance batches took 16.072 s of parallel wall time. Arm-specific CLI times below overlap.

| Workflow | Final exact /28 | Final correct facts /28 | Write CLI s | Maintenance CLI s | Input tokens | Cached input | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 13 | 28 | 46.144 | 14.816 | 346,652 | 300,032 | 1,322 |
| Quiet | 28 | 28 | 42.294 | 13.861 | 354,931 | 290,816 | 1,006 |
| Retrospective | 6 | 28 | 54.217 | 14.676 | 366,295 | 293,632 | 1,263 |

The second correctness column is post-run inspection of all exact-line misses in their document contexts. The ordinary and retrospective misses at completion added owner, scope, or editorial context around the correct fact. The classification decisions above are separate from the rendered-fact denominator. The final 36 Markdown files and 1,152 scored snapshot fields passed the offline receipt check. Model-token deltas match cumulative CLI and session evidence. Human time, provider charges, and model attention were unmeasured.

One seed and one timed agent per arm show what these three writers did. Enabling references at different stages and varying advisories bundles two factors. The [two separate matched cohorts](MATCHED-RESULTS.md) isolate guidance by offering all editors the same live, pinned, and local options. They show that reference availability and actual link selection can be enough for propagation, with mixed quiet-advice adoption and no additional Alder propagation after the retrospective previews on this corpus. The [search follow-up](HIDDEN-RESULTS.md) then distinguishes genuine initial absence from a missing hint.

## Reproduction

Run when model access is available, using a fresh path. The scheduled clock waits the full interval.

```sh
python3 -B -m portable.research.longitudinal.run /tmp/blockify-scheduled-new
python3 -B -m portable.research.longitudinal.summarize portable/research/longitudinal/receipts/live
python3 -B -m portable.research.longitudinal.verify_receipts portable/research/longitudinal/receipts/live
```

The replay and verification commands use the committed evidence offline. The compact pilot is separate and preserves a malformed ordinary maintenance output. The model availability and resume probes also remain separate.

[Frozen schedule and criteria](PROTOCOL.md) · [Hourly receipts and artifacts](receipts/live/) · [Pilot receipts](receipts/pilot/)
