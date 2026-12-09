# Blockify decision experiment

This small synthetic trial asks two independent questions. Does the author want a mutable fact to stay synchronized across uses? Does a retrieved live source govern the precise fact, with the same owner, scope, and polarity? An incident quotation can match a live source exactly while needing a fixed copy. A new policy may need shared ownership before a suitable source exists.

## Method

The runner uses eight invented sources and ten hand-labeled passages. Each route sees the same text, usage context, owner, scope, and lexical shortlist. Retrieval ranks unique case-folded word sets by Jaccard overlap, keeps up to two positive-overlap sources, and uses source ID to break ties. The baseline uses usage keywords and exact text plus owner, scope, and live status. Jev receives one Noul question for intent and one per shortlisted source. The runner chooses the highest source probability at or above 0.5 and uses the same threshold for intent. The labels are absent from the model request. The threshold is an exploratory scoring convention.

A preliminary run showed that the word “at” let the intended recall-gap source through. The follow-up changed “Pickup stops at 12 p.m.” to “Pickup stops midday.” while keeping its meaning and gold source. The initial request and response survive in [blockify.exploratory.json](blockify.exploratory.json). The following table describes the follow-up and [its raw receipt](blockify.receipt.json).

## Results

Probabilities in parentheses are actual Noul outputs. See the replay for all rejected candidates as well.

| Case | Intent expected | Jev intent | Source expected | Baseline source | Jev source or strongest rejected candidate |
|---|---|---|---|---|---|
| Exact live rule | Shared | Shared (0.99) | orchid-hours | orchid-hours | orchid-hours (1.00) |
| Paraphrased badge expiry | Shared | Shared (0.99) | orchid-badges | None | orchid-badges (0.99) |
| Identical text, different owner | Shared | Shared (0.76) | None | None | Rejected orchid-hours (0.40) |
| Identical text, different scope | Shared | Shared (0.92) | None | None | Rejected orchid-hours (0.02) |
| Opposite policy | Shared | Shared (0.92) | None | None | Rejected orchid-access (0.01) |
| Genuinely new mutable fact | Shared | Shared (0.96) | None | None | Rejected both (0.00) |
| Fixed historical quotation | Local | Local (0.01) | orchid-hours | orchid-hours | orchid-hours (1.00) |
| Independent personal note | Local | Local (0.02) | None | None | Rejected orchid-delay (0.02) |
| Zero-overlap paraphrase | Shared | Shared (0.97) | oak-pickup | None | Empty shortlist |
| Shared policy with obsolete source | Shared | Local (0.42) | None | None | Rejected both (0.01) |

Lexical retrieval reached three of four existing sources. Among the available positive matches, exact source selection found two and Jev found all three. Both returned no source for all six no-source controls. In the intent judgment the baseline got ten of ten and Jev got nine. Combining the independent decisions yielded eight of ten correct suggestions for each approach. The baseline missed the badge paraphrase and the absent pickup source. Jev missed the absent pickup source and misread the shared intent for the archived-only case, even though it correctly rejected the archived candidate. On the preliminary run, Jev selected the pickup source at 0.98 when retrieval supplied it and also missed intent on the archived-only case at 0.37.

The useful gain here is finding an equivalent source already in the shortlist. The identical-text wrong-owner score reached 0.47 in the preliminary run and 0.40 in the follow-up despite explicit owner metadata. Machine-readable owner and scope should remain eligibility checks. A no-match route warrants review because the fact may be new, the target unavailable, or retrieval incomplete. This constructed set contains clear intent clues that favor the simple baseline and stress cases chosen by the author. It does not establish a production error rate or calibrated probabilities.

## Review workflows

- **Retrospective scan.** Work from an explicitly selected corpus. Segment passages and retain document, revision, and byte range. Retrieve only sources the reviewer may see. Show proposed live links, fixed quotes, and potential new shared facts in a dry-run report with context, candidate IDs, evidence counts, and uncertainty. Submit any approved conversion only against the document revision reviewed.
- **Write-time suggestion.** Run on changed spans when a writer requests a suggestion or in a nonblocking review step. Resolve exact eligible sources first and report semantic alternatives with owner, scope, and polarity evidence. Keep original text on unavailable evidence or service failure. Apply a live link only after the writer confirms sharing intent and the target, using a fresh conditional save. A fixed quotation can stay as text or become a separately approved pinned reference. A new shared fact can be proposed for review with its owner and scope. The prototype evaluates suggestions and never edits files or sends private corpus data.

## Reproduce

Preview statements in your own explicitly named Markdown files against the current heads of a local store:

```sh
python3 -B -m portable.research.blockify_preview path/to/store.sqlite manual.md checklist.md
```

The JSON reports the filename, line number, exact-text or lexical candidates, block revisions, repetition across distinct input files, and review flags. The preview uses punctuation-ended lines and skips common Markdown markup and existing connected occurrences. A file with invalid UTF-8 or damaged snapshot boundaries appears under `skipped_files`. Repetition uses explicit signals such as schedules, policy language, or recurring periods. The same wording can have different owners, and lexical overlap can include contradictory text. Review the owner, scope, polarity, and intent before linking. Zero lexical coverage calls for broader search. The command uses a read-only SQLite connection and outputs locally to stdout.

Replay the synthetic decision experiment with these commands.

```sh
python3 -B portable/research/blockify.py --receipt portable/research/blockify.receipt.json
python3 -B portable/research/blockify.py | python3 /Users/wisdomhappy/claude-system/scripts/jev.py --request -
```

The first command replays the recorded evidence offline. The second sends only the synthetic request and requires configured access. The final call resolved to `jev-1.14.0`, with 3,958 input tokens, 576 output tokens and 0.202 seconds observed by the shared caller. The preliminary call used 4,248 input and 624 output tokens. [TypeSafe documentation](https://docs.typesafe.ai/llms.txt)
