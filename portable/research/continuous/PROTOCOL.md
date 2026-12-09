# Continuous Global Blocks agent pilot

This local pilot compares two persistent Codex app-server threads using GPT-6 Luna at low effort.
Each uses the same synthetic dispatch queue, file tools, scope rules, and explicit freshness
contract. Both can fetch several current documents in one read and may reuse safe fixed material.
Both get their next case immediately on terminal completion. No timer drives ticket release.

The frozen queue contains 320 reproducible 16-row tickets in four operational queues. Every
ticket needs two live sources, an initially identical independent owner's policy, and an immutable
north revision-1 pin. After the sixth completed turn and every 12 thereafter, a synthetic publisher
advances alternating live sources and a decoy which the agents cannot read. Each arm receives the
same canonical revision sequence from a separate SQLite replica at the same local work index,
which allows both to keep working at their own speed. There is no shared transcript, workspace, or
cross-agent messaging. The independent partner and archive never advance. The task seed, cases,
precedence, revision timetable, and exact value oracle are fixed in workload.py. Turn failures end
that arm except an explicitly interrupted capped turn, which is recorded as incomplete.

The treatment uses ActiveDelivery and the Codex adapter renderer from sibling commit 69a493f,
loaded by Git object. The experiment driver records only framed source documents returned to that
thread by its real custom tool, calls the sibling adapter at the next turn boundary, and appends
its correction to the ticket prompt. This is a driver injection, distinct from native hook
delivery. Pending corrections, exact prompt, source tool results, native tool completion, and
acknowledgement receipts are separately logged. Applied use is evidenced by artifacts.
The baseline gets the exact same ticket prompt and tool contract, with an empty correction field.
Correctness and baseline freshness are never knowingly compromised by withholding source tools.

Primary outcome is the count and fraction of exact on-disk artifacts among matched attempted
tickets. A missing or malformed artifact counts as incorrect. Also report unmatched tickets,
per-field and per-scope errors, and first ticket after a source edit. At each intervention capture
the previous artifact before and immediately after the edit as a drift diagnostic. Prior artifacts
are signed at issue, so the diagnostic is separate from their original score. Costs are provider
reported gross input and output tokens per exact correct ticket and per arm on the same matched
prefix, with cached input and reasoning output shown separately. There is no dollar meter.

Each participant stops at the first boundary after 3,600 seconds in live turns, 320 turns, or at a
cap, quota or genuine transport failure. The scope of active time is the monotonic sum from
turn/start dispatch to terminal notification, including provider/tool latency. Fixture setup and
turn gaps are excluded. No minimum duration is inferred from wall-clock presence. One active
turn runs at a time per arm. Each turn has a 120-second deadline and up to 10 admitted file calls.
Ceilings per arm are 320 turn dispatches, 1,600 file calls and 1,600 observed provider step updates,
with interruption high-water marks of 15,000,000 gross input, 2,000,000 uncached input, and 150,000 output tokens.
Token and provider-step limits use streamed Codex telemetry, with an interrupt at the next
observation. Codex does not expose hard per-response billing caps, and in-flight work or retries
can overshoot or escape telemetry. The experiment asserts only the exact tool and turn caps.
Model fallback is disabled, context is limited to 24,576 before model reservation, and
auto-compaction is requested at 16,000. Any provider, model, capacity or deadline failure is
reported with accumulated evidence. No auto-retry after a scored run starts.

One participant per condition permits a descriptive paired comparison. Variation between
sessions, caching, compaction, a single synthetic workload and the delivery transport limit
interpretation. Turn or artifact counts are repeated work by the same two agents.
