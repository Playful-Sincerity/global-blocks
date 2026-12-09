# Longitudinal Blockify authoring protocol

## Question

Across the same writing and audit workload, how soon does each workflow bring maintained documents into agreement with an authoritative change, and how often does it preserve independently governed or fixed material? Can a one-time scan move an established literal corpus toward the immediate propagation available to authors who use links during drafting?

## Treatments

- **Ordinary** uses a section-based Markdown editor, the full authoritative catalog, conversation history, and explicit audits of all prior artifacts. It can revise any existing section during each maintenance slot, including several files in a single call.
- **Quiet** uses the same packet and editor. It can write a live reference instead of prose. In predefined slots a passive advisory reports the existing source lookup's candidates and risks for specific draft facts. The advisory never denies a write or requires a retry.
- **Retrospective** begins with the ordinary editor contract. At the middle audit it receives one real read-only corpus preview and gains the same live-reference option as Quiet. Later turns can edit or insert references, with no repeat scan.

Each arm uses one separate persistent GPT-6 Luna CLI session at low effort and starts from the same artifact and independent SQLite databases seeded identically. The only treatment-specific affordances are references and suggestions described above. All arms see owner, scope, current source text, retired source and proposal. Each audit uses the same editing contract, mutable scope, and requested review. No external tools are needed. The runner saves submitted actions through the portable Store API and emits materialized Markdown. This is a controlled editor adapter, without production hook installation, FUSE mount or external notification.

## Scheduled run

| Minute | Work | Maintenance |
| --- | --- | --- |
| 0 | Draft a reusable two-depot guide | |
| 8 | Write historical minutes and a fictional radio scene | |
| 16 | Draft a training card, a fixed print release and an inventory card | |
| 24 | Commit Alder revision 2, take immediate snapshots, draft a field brief | Matched audit |
| 33 | Draft a regional FAQ | Matched audit and one-time scan only in Retrospective |
| 42 | Reply to a partner who found outdated guidance | |
| 51 | Commit Alder revision 3, take immediate snapshots, draft a crew circular | Matched audit |
| 61 | Write the final relief checklist | |

Alder's 18:00 default moves to 19:30 and then to 20:15. Independently owned Birch begins with the same sentence and retains it. Vale's handoff governs both sites. The 17:00 retired Alder default is stale as live guidance and happens to match an active booking-specific override. Historical minutes and fictional dialogue retain their words and the print release carries an explicit in-brief decline. A repeated draft rule warrants a proposal and the repeated blue-tin observations are independent. Proposal creation is outside the brief's authorization.

The quiet arm deliberately exposes a hint for the initial guide and fixed print release but gives the initial training card no hint. Exposure means the prompt carried a candidate. Internal attention is unobserved. The declined decision comes from the simulated commissioning author and is part of the packet; the writer's behavior is measured separately. All agents can see the source catalog throughout.

## Scoring and time accounting

The frozen gold in `plan.py` specifies one exact canonical line per factual section, as requested in the briefs. A separate source-identity check catches a mislinked source even if it currently renders the right words. Fixed prose with a link fails authority. Optional linking to the authorized source is structurally correct even for an independently governed control. Missing fields, invalid edits and failed turns receive no credit. Freeform editorial sections are retained for inspection and are outside the exact-line measure.

Compare the same factual sections already commissioned immediately before revision 2 at both intervention windows. Keep the full expanding corpus as a secondary view. Within each mutation window report prior state, immediate live propagation, state after authoring new work and final state after maintenance. Report new draft sections separately when useful. Preserve any unsuccessful maintenance, wrong-owner link, stale line, and refusal or missing output. Retain the proposal decisions independently of rendered content.

Use real monotonic elapsed seconds for the overall clock and the CLI budget by arm and stage. Successful CLI usage is cumulative across resumed turns and requires differencing. Report per-turn failures or ambiguous deltas instead of silently imputing. Wall-clock CLI time includes harness/provider startup and is distinct from summed arm times under concurrency. Scheduled idle is tracked separately. Human attention and provider dollar charges are outside instrumentation.

This is one synthetic seed with one session per treatment. The study exercises a composed workflow, with no estimate of an independent hint effect or a population failure rate. The pilot uses a subset of waves with compressed scheduling and separate sessions. Pilot outputs are excluded from study scores.
