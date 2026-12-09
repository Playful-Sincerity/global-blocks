# Active-context correction at scale

The experiments used synthetic sources, session IDs and contents. They measure a local SQLite routing design, a legacy hook executed as a Python subprocess, and calls to the standalone ActiveDelivery API. No model, mounted filesystem, native tool boundary, network or billed tokens enter these measurements.

## Results

### SQLite routing discovery

Each cell shows p50 / p95 / p99 in milliseconds. One observation is a timed discovery call for one change event. Each scenario and arm has 202 measured calls at each scale, pooled across two seeds with 101 trials each after warmup.

<!-- sqlite-routing:start -->
| Sources and subscriptions | Single edit, scan discovery | Single edit, indexed discovery | Burst, scan discovery | Burst, indexed discovery |
| :--- | ---: | ---: | ---: | ---: |
| 1,000 | 0.030 / 0.034 / 0.035 | 0.006 / 0.008 / 0.010 | 0.063 / 0.069 / 0.073 | 0.017 / 0.022 / 0.023 |
| 10,000 | 0.245 / 0.261 / 0.280 | 0.006 / 0.010 / 0.012 | 0.757 / 0.786 / 0.818 | 0.124 / 0.152 / 0.171 |
| 100,000 | 2.934 / 3.892 / 5.380 | 0.019 / 0.031 / 0.062 | 12.539 / 15.211 / 25.447 | 2.533 / 3.289 / 5.155 |
| 250,000 | 7.422 / 9.793 / 13.814 | 0.021 / 0.028 / 0.032 | 34.497 / 42.570 / 56.507 | 7.236 / 9.380 / 11.979 |
<!-- sqlite-routing:end -->

At 250k, p95 discovery fell from 10.564 to 0.029 ms for an unrelated edit and from 10.359 to 0.027 ms for a pins-only edit. Both delivered zero corrections. A source with 2,500 live subscribers took 12.348 versus 1.263 ms to discover, and churn took 17.994 versus 1.303 ms. Gated idle discovery was 0.024 versus 0.022 ms. The full-scan plan used `SCAN d`. The indexed plan used `SEARCH d USING COVERING INDEX live_by_source_revision (block_id=? AND seen<?)`.

For the complete synthetic cycle at 250k, p95 fell from 18.424 to 6.659 ms for a single edit, from 54.097 to 35.076 ms for 2,500 subscribers and from 248.394 to 174.731 ms for a burst. Each arm delivered 2,778,437 measured corrections, with zero drops, duplicates or unexpected deliveries. Each suppressed 736,713 replayed packets. At 250k, process peak RSS ranged from 298.7 to 310.2 MiB.

### Standalone ActiveDelivery with distributed subscriptions

Each timing cell shows p50 / p95 / p99 in milliseconds. One observation is one session in a single seeded sweep at the given scale. Idle includes every session. Offer and acknowledgement include only hot-source recipients and sum the relevant API calls for each recipient. At 1k, the hot-source p95 and p99 both equal the maximum of 10 observations.

<!-- standalone-api:start -->
| Fixture subscriptions | Idle sessions (n) | Hot recipients (n) | Idle poll | Hot-source offer | Hot-source acknowledgement |
| :--- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 100 | 10 | 0.465 / 0.844 / 1.163 | 0.659 / 1.041 / 1.041 | 0.561 / 0.735 / 0.735 |
| 10,000 | 500 | 100 | 0.409 / 0.556 / 0.663 | 0.656 / 0.879 / 1.479 | 0.581 / 0.750 / 0.841 |
| 100,000 | 2,000 | 1,000 | 0.559 / 0.869 / 1.382 | 0.849 / 1.354 / 2.394 | 0.670 / 1.042 / 1.981 |
| 250,000 | 5,000 | 2,500 | 0.559 / 0.818 / 1.282 | 1.120 / 2.229 / 3.468 | 0.821 / 1.636 / 2.704 |
<!-- standalone-api:end -->

The original run used `69a493fe0154b66d0ef4c8088dbb08f10e4051be`. All polls used `SEARCH o USING INDEX sqlite_autoindex_active_observations_2 (session=?)`. The 250k fixture excluded 49,470 seeded pins and returned all 2,500 hot-source corrections and 4,478 burst corrections in batches of up to four. Replayed offers were stable and duplicate acknowledgements advanced zero rows. A 1,502-byte body produced a reread request. These were sequential local SQLite calls across 5,000 sessions at the largest scale, with about 50 fixture subscriptions per session on average.

### Standalone ActiveDelivery with one large session

Each timing cell shows p50 / p95 / p99 in milliseconds. One observation is one trial on the same session and local database. Each scale has 101 measured trials after five warmups. Each trial measures one quiet `pending()`, publishes one source revision, then measures the resulting `pending()` and `acknowledge()` separately. All 303 measured revisions were acknowledged.

<!-- single-session:start -->
| Live observations | Quiet poll | One changed source, offer | Acknowledgement |
| :--- | ---: | ---: | ---: |
| 1,000 | 0.598 / 1.393 / 3.652 | 0.817 / 2.171 / 2.819 | 0.601 / 1.868 / 3.227 |
| 10,000 | 2.666 / 4.315 / 5.468 | 2.986 / 5.460 / 6.714 | 0.747 / 1.145 / 3.166 |
| 100,000 | 22.828 / 24.513 / 26.754 | 23.161 / 24.522 / 25.427 | 0.796 / 0.948 / 1.062 |
<!-- single-session:end -->

The probe bulk-seeded live observations and called the public API on the integrated source snapshot at `f558f401db33a417948a9ab40dfc4b9b60c67829`. The quiet poll traced `BEGIN IMMEDIATE` at all three sizes. At 100k live observations in one session, the quiet and one-changed-source polls both took about 23 ms at p50.

### Standalone ActiveDelivery with concurrent polling and publishing

Eight threads with independent sessions and SQLite connections each held 1,000 live observations, including a common source. One SQLite publisher advanced that source in WAL mode. Each arm ran 101 measured publish rounds after five warmups, alternating order. Pollers started with a barrier, and the publisher attempted its write after a 4 ms delay. Workers bounded the load phase to 100 polls, then checked for convergence after the publisher finished if they had yet to acknowledge. Publisher lock wait measures SQLite's `BEGIN IMMEDIATE` call, after connection setup. Each poll or acknowledgement is one call, so call-level distributions include multiple observations within some rounds.

<!-- concurrent-api:start -->
| Measurement | Observations (n) | p50 / p95 / p99 (ms) |
| :--- | ---: | ---: |
| Publisher lock wait, isolated | 101 | 0.175 / 0.305 / 0.345 |
| Publisher lock wait, eight pollers | 101 | 3.514 / 144.976 / 458.652 |
| Quiet poll, eight pollers | 4,476 | 0.537 / 10.891 / 62.374 |
| Offer poll, eight pollers | 808 | 22.596 / 94.436 / 126.682 |
| Acknowledgement, eight pollers | 808 | 0.278 / 0.903 / 1.921 |
<!-- concurrent-api:end -->

No poll, acknowledgement or publisher returned a SQLite error. All 808 measured recipient rounds eventually observed and acknowledged the expected revision. In 17 recipient rounds, the load-phase poll cap was reached. The maximum publisher lock wait rose from 0.389 ms in isolation to 660.855 ms with pollers. The comparison reflects concurrent poll and acknowledgement workload as a whole. A quiet `pending()` itself acquires a write transaction, as confirmed by tracing.

In an exploratory run, a publisher waited 568.643 ms while all eight workers reached the load-phase polling cap. That harness ended the workers before the commit and later rejected catch-up offers because it assumed the immediately previous revision had been acknowledged. Its raw receipts preserve the stall and the measurement error. The convergence run waits for commit after the load cap and tracks each recipient's last successful acknowledgement.

## Reproduce

The routing and legacy runs use the portable base `95dae7be46bc7f6fa3c59122dbd6cc6341e1df39`.

From the repository root, using Python 3 and its standard library:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.run --output /tmp/gb-routing-new
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.api_probe --output /tmp/gb-api-new
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.api_stress --output /tmp/gb-api-stress-new
```

The API probe loads `portable/active_delivery.py` from the integrated checkout by default. It records the exact module SHA-256. To verify the original module bytes in a checkout that has that version, pass `--expected-sha256 a061fb50ebc9f59e993ad6a3e80044a98ad8ef9d646b1047e82f89884eb5034b`. To retrieve that version from available Git history as well, add `--commit 69a493fe0154b66d0ef4c8088dbb08f10e4051be`. The tools write new receipts and use temporary synthetic fixtures.

Run `python3 -m portable.research.correction_scale.report_tables --check` to verify the published tables against the receipt summaries.

## SQLite routing

Each fixture uses equal numbers of sources and subscriptions. The 1k, 10k, 100k and 250k fixtures contain 100, 500, 2,000 and 5,000 sessions and have one hot source with 10, 100, 1,000 and 2,500 live subscribers, respectively. Other sources have seeded assignments with about 20% pinned subscriptions. Reserved cases cover a source with one live subscriber, eight pins on a source without live subscribers, and a source without any subscriptions. The burst updates both reserved and sampled sources, changing 1% of sources plus the reserved four. Churn replaces 1% of dependency rows before a mixed 20-source edit.

Both arms have the same SQLite schema, heads, immutable revision rows, subscriptions, epoch check, current change window, fixture mutations and in-order output. The control scans all dependency rows and looks each live candidate up in the change set. The indexed route walks changed heads and looks up live dependencies with `seen < head`. Both sort the same output by session and source. The index is present in both fixtures, so publish timing includes its maintenance in both arms. The full-scan arm represents a stronger control than reparsing transcripts or reading every revision body.

Each arm runs in a fresh process and database, with paired workloads for seeds 7301 and 9157. The runner shuffles paired arm order across fixture and seed combinations, and shuffles scenarios within each trial. Each pair has five warmup and 101 measured trials per scenario. This is a warm local single-worker benchmark, with ordinary host activity. It measures wall time using `perf_counter_ns`. The distributions pool the two seeds with empirical nearest-rank percentiles. The receipts retain the per-seed trials and order.

The discovery timer covers the epoch query and any routing query, including materializing the result. Separate timers cover publishing, simulated packet formation and delivery, and SQLite acknowledgement updates. A separate ungated idle sample executes the SQL over an empty change window. Both measured arms use the same generation gate in ordinary idle requests. Process peak RSS includes Python fixtures, reference state, database libraries and SQLite state. Each arm is measured in a fresh process with the same index, so RSS is a footprint observation for this runner.

A separate Python state replay checks exact session, source, observed revision and current revision tuples, and verifies the final persisted observation rows. The synthetic inbox caps each JSON packet at eight tuples and 128 bytes. It replays every packet in the churn scenario to simulate a lost acknowledgement. The reference checks duplicates, dropped items and unexpected deliveries after packet decoding. Each event drains and acknowledges before the next event. The fixture's temporary set of changed keys does not provide production reconnect or crash semantics.

## Legacy hook

The runner invokes the existing `check-stale.py` with its actual JSON input, transcript parser, read log, epoch files and filesystem resolver. The synthetic store has 1,000 block directories and 999 transcript markers. The cost includes starting Python. The epoch fast path, forced normal no-change check and unrelated-change check each have 31 repetitions. The targeted live revision, transcript-only pin and whole-report deduplication are individual behavioral probes. The subprocess p50 / p95 / p99 was 25.613 / 26.922 / 70.008 ms on the epoch fast path, 64.878 / 73.297 / 81.812 ms for a forced no-change scan and 66.119 / 70.292 / 70.956 ms for an unrelated edit. At 31 samples the p99 equals the maximum. The hook reported a stale notice for the transcript-only pin and suppressed the exact repeat.

## Standalone ActiveDelivery

The scaled fixture bulk-loads live observations into its SQLite schema so setup time excludes thousands of separate tool reads. An extra 12-source burst document forces batching on one session. Separate public API witnesses exercise framed reads, partial-read rejection, pin exclusion, cross-session acknowledgement rejection, stable retry across reopen, superseded and duplicate acknowledgements, and oversized UTF-8 bodies. The reread case uses the real observation entry point before polling a subset of affected sessions.

At each scale, the probe calls `pending()` for every session after each scenario and exhausts every batch with the public `acknowledge()` API. A synthetic client checks the exact revision and body, tests replay in the hot-source case, and verifies that each session becomes quiet. The timings separate zero-result sessions from sessions with work. For a stale session, `pending_ns` sums its nonempty offers and `ack_ns` sums its successful acknowledgements. The final empty poll and retries have their own fields. The API uses a session-first index and compares observed revisions to the head on each poll. The change-set routing arms use a source-first index to find affected sessions. Their timings have different work boundaries.

## Evidence

- `receipts/raw.jsonl.gz` contains the raw SQLite and legacy-hook observations, execution environment, source hashes, query plans and process RSS.
- `receipts/summary.json` contains the SQLite and legacy-hook distributions and delivery accounting.
- `receipts/api-raw.jsonl.gz` contains every per-session API observation, test witnesses, source hash and query plans.
- `receipts/api-summary.json` contains the per-session API distributions and delivery accounting.
- `receipts/stress-raw.jsonl.gz` and `receipts/stress-summary.json` contain the concentrated-session and publisher-contention results. The `stress-exploratory-*` files preserve the original capped run.
- [Read-only precheck experiment](read-gate.md) covers matched contention, one large session, cold processes and deterministic interleavings. Its raw receipts use the `gate-*` prefix.
