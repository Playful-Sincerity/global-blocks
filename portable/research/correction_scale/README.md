# Active-context correction at scale

Three experiments used synthetic sources, session IDs and contents. The first measures a local SQLite routing design on the existing portable store schema. The second executes the existing legacy hook as a Python subprocess against a disposable file store. The third invokes the sibling standalone ActiveDelivery API through a synthetic client. No model, mounted filesystem, native tool boundary, network or billed tokens enter these measurements.

## Results

Measured on an Apple M5 (arm64), Python 3.14.7 and SQLite 3.53.4. Each SQLite cell shows p50 / p95 / p99 in milliseconds from 202 measured trials per scenario and arm.

| Sources and subscriptions | Single edit, scan discovery | Single edit, indexed discovery | Burst, scan discovery | Burst, indexed discovery |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.465 / 0.844 / 1.163 | 0.659 / 1.041 / 1.041 | 0.561 / 0.735 / 0.735 |
| 10,000 | 0.409 / 0.556 / 0.663 | 0.656 / 0.879 / 1.479 | 0.581 / 0.750 / 0.841 |
| 100,000 | 0.559 / 0.869 / 1.382 | 0.849 / 1.354 / 2.394 | 0.670 / 1.042 / 1.981 |
| 250,000 | 0.559 / 0.818 / 1.282 | 1.120 / 2.229 / 3.468 | 0.821 / 1.636 / 2.704 |

Each idle distribution includes all fixture sessions. Each hot-source distribution includes only the 10, 100, 1,000 or 2,500 recipients respectively, so the 1k fixture's p95 and p99 are both the maximum. All polls used `SEARCH o USING INDEX sqlite_autoindex_active_observations_2 (session=?)`. The 250k fixture excluded 49,470 seeded pins, offered all 2,500 hot-source corrections and 4,478 burst corrections, and took up to four items per offer. The synthetic client verified exact recipients, revisions and bodies. Replayed offers were stable and duplicate acknowledgements advanced zero rows. A 1,502-byte body produced a reread request. The API test is sequential and measures SQLite calls on the warmed local host.

## Reproduce

The routing and legacy runs use the portable base `95dae7be46bc7f6fa3c59122dbd6cc6341e1df39`.

From the repository root, using Python 3 and its standard library:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.run --output /tmp/gb-routing-new
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.api_probe --output /tmp/gb-api-new
```

The second command uses `git show` to load the exact recorded sibling API and requires that Git object to be available locally. Pass `--commit` to select another compatible version. Neither command overwrites an existing receipt. The scalable setup writes synthetic fixtures in temporary directories. It makes no requests to external services.

## SQLite routing

Each fixture uses equal numbers of sources and subscriptions. The 1k, 10k, 100k and 250k fixtures contain 100, 500, 2,000 and 5,000 sessions and have one hot source with 10, 100, 1,000 and 2,500 live subscribers, respectively. Other sources have seeded assignments with about 20% pinned subscriptions. Reserved cases cover a source with one live subscriber, eight pins on a source without live subscribers, and a source without any subscriptions. The burst updates both reserved and sampled sources, changing 1% of sources plus the reserved four. Churn replaces 1% of dependency rows before a mixed 20-source edit.

Both arms have the same SQLite schema, heads, immutable revision rows, subscriptions, epoch check, current change window, fixture mutations and in-order output. The control scans all dependency rows and looks each live candidate up in the change set. The indexed route walks changed heads and looks up live dependencies with `seen < head`. Both sort the same output by session and source. The index is present in both fixtures, so publish timing includes its maintenance in both arms. The full-scan arm represents a stronger control than reparsing transcripts or reading every revision body.

Each arm runs in a fresh process and database, with paired workloads for seeds 7301 and 9157. The runner shuffles paired arm order across fixture and seed combinations, and shuffles scenarios within each trial. Each pair has five warmup and 101 measured trials per scenario. This is a warm local single-worker benchmark, with ordinary host activity. It measures wall time using `perf_counter_ns`. The distributions pool the two seeds with empirical nearest-rank percentiles. The receipts retain the per-seed trials and order.

The discovery timer covers the epoch query and any routing query, including materializing the result. Separate timers cover publishing, simulated packet formation and delivery, and SQLite acknowledgement updates. A separate ungated idle sample executes the SQL over an empty change window. Both measured arms use the same generation gate in ordinary idle requests. Process peak RSS includes Python fixtures, reference state, database libraries and SQLite state. Each arm is measured in a fresh process with the same index, so RSS is a footprint observation for this runner.

A separate Python state replay checks exact session, source, observed revision and current revision tuples, and verifies the final persisted observation rows. The synthetic inbox caps each JSON packet at eight tuples and 128 bytes. It replays every packet in the churn scenario to simulate a lost acknowledgement. The reference checks duplicates, dropped items and unexpected deliveries after packet decoding. Each event drains and acknowledges before the next event. The fixture's temporary set of changed keys does not provide production reconnect or crash semantics.

## Legacy hook

The runner invokes the existing `check-stale.py` with its actual JSON input, transcript parser, read log, epoch files and filesystem resolver. The synthetic store has 1,000 block directories and 999 transcript markers. The cost includes starting Python. The epoch fast path, forced normal no-change check and unrelated-change check each have 31 repetitions. The targeted live revision, transcript-only pin and whole-report deduplication are individual behavioral probes.

## Standalone ActiveDelivery

The probe loads the API from the pinned sibling commit. The scaled fixture bulk-loads live observations into its SQLite schema so setup time excludes thousands of separate tool reads. An extra 12-source burst document forces batching on one session. Separate public API witnesses exercise framed reads, partial-read rejection, pin exclusion, cross-session acknowledgement rejection, stable retry across reopen, superseded and duplicate acknowledgements, and oversized UTF-8 bodies. The reread case uses the real observation entry point before polling a subset of affected sessions.

At each scale, the probe calls `pending()` for every session after each scenario and exhausts every batch with the public `acknowledge()` API. A synthetic client checks the exact revision and body, tests replay in the hot-source case, and verifies that each session becomes quiet. The timings separate zero-result sessions from sessions with work. For a stale session, `pending_ns` sums its nonempty offers and `ack_ns` sums its successful acknowledgements. The final empty poll and retries have their own fields. The API uses a session-first index and compares observed revisions to the head on each poll. The change-set routing arms use a source-first index to find affected sessions. Their timings have different work boundaries.

## Evidence

- `receipts/raw.jsonl.gz` contains the raw SQLite and legacy-hook observations, execution environment, source hashes, query plans and process RSS.
- `receipts/summary.json` contains the SQLite and legacy-hook distributions and delivery accounting.
- `receipts/api-raw.jsonl.gz` contains every per-session API observation, test witnesses, source hash and query plans.
- `receipts/api-summary.json` contains the per-session API distributions and delivery accounting.
