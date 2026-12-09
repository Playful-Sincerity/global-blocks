# Read-only precheck for ActiveDelivery

Both arms use the standalone API from the synthetic integration snapshot `f558f401db33a417948a9ab40dfc4b9b60c67829`. The diagnostic subclass in [api_read_gate.py](api_read_gate.py) checks whether the session has an observed revision behind a source head. It uses a read transaction and an existence query with `LIMIT 1`. An empty snapshot returns immediately. On a hit it closes the reader and calls the original `pending()`, which rereads the state and creates or reuses tokens under its existing write transaction. The precheck issues no token, changes no observation or cursor, and uses the original `acknowledge()` for every acknowledgement.

## Eight pollers and one publisher

Both arms replay the [original contention protocol](api_stress.py). Eight independent sessions and SQLite connections observe 1,000 sources each in WAL mode and race a publisher that advances one common source. The publisher starts after the same 4 ms delay. The polling cap and post-commit convergence checks are identical. Two pairs reverse the arm order, with 101 measured rounds and five warmups per arm in each pair. Publish rows are per round. Poll and acknowledgement rows pool individual calls, so their counts depend on how many polls fit before the publication. All timing cells are p50 / p95 / p99 in milliseconds.

| Measurement | Original | Read precheck |
| :--- | ---: | ---: |
| Publisher lock wait, isolated | 0.204 / 0.355 / 0.397 | 0.186 / 0.279 / 0.318 |
| Publisher lock wait, eight pollers | 3.498 / 91.590 / 462.465 | 0.071 / 0.128 / 0.158 |
| Publisher transaction total, eight pollers | 3.932 / 91.911 / 462.848 | 0.716 / 1.017 / 1.480 |
| Quiet poll, eight pollers | 0.554 / 10.960 / 60.424 | 6.061 / 6.873 / 7.562 |
| Offer poll, eight pollers | 23.400 / 97.022 / 129.050 | 11.802 / 67.814 / 97.388 |
| Acknowledgement, eight pollers | 0.406 / 1.630 / 4.380 | 0.268 / 1.566 / 10.324 |

Publisher lock-wait p95 was 94.089 ms and 64.705 ms in the two original-arm runs and 0.126 ms and 0.128 ms in the corresponding read-precheck runs. Maximum wait was 554.211 ms and 0.190 ms, respectively. Both arms had zero SQLite errors, zero adverse rounds and 1,616 of 1,616 expected revisions observed and acknowledged. Fourteen original-arm recipient rounds reached the load poll cap. The precheck reached it zero times. Quiet calls fell from 6,652 to 1,707 as publishers committed sooner. The original arm had the lower quiet-call median, and the precheck had the higher acknowledgement p99.

## One resident session

One sample consists of a quiet poll, a source update, a hit poll and its acknowledgement. There are 202 measured samples per scale and arm. The changed source is first in the fixture's source-ID order, so the existence query can stop at the first observation on a hit. The quiet case must check every observation. All timing cells are p50 / p95 / p99 in milliseconds.

| Live observations | Arm | Quiet poll | One changed source, offer | Acknowledgement |
| ---: | :--- | ---: | ---: | ---: |
| 1,000 | Original | 0.578 / 0.703 / 0.808 | 0.796 / 0.946 / 1.129 | 0.601 / 0.730 / 2.267 |
| 1,000 | Read precheck | 0.532 / 0.717 / 1.109 | 1.208 / 1.594 / 1.964 | 0.599 / 0.757 / 0.905 |
| 10,000 | Original | 2.466 / 2.885 / 3.127 | 2.732 / 3.167 / 3.686 | 0.655 / 0.857 / 2.245 |
| 10,000 | Read precheck | 2.240 / 3.218 / 6.101 | 3.137 / 5.233 / 6.476 | 0.654 / 1.520 / 3.142 |
| 100,000 | Original | 22.014 / 28.433 / 38.979 | 22.393 / 27.104 / 49.338 | 0.756 / 1.083 / 2.290 |
| 100,000 | Read precheck | 21.721 / 23.153 / 27.826 | 23.848 / 25.636 / 36.243 | 0.772 / 0.962 / 1.452 |

All 606 changed-source trials per arm acknowledged the expected revision and body. The read precheck increased the median offer time at every size. This is the cost of the extra read before the original write path in the single-session case.

## First call from a fresh process

Each size, case and arm has 21 fresh Python processes. This is process-cold with a new SQLite connection per operation. The fixture was already on disk and OS caches were left in place. Each process times `Store` schema setup and `ActiveDelivery` initialization before timing the first API poll. The parent separately times subprocess wall time, including process startup, imports, setup and the API work. All timing cells are p50 / p95 in milliseconds. The JSON retains p99, which equals the maximum with 21 observations.

| Live observations | Arm | Quiet first poll | Changed first poll |
| ---: | :--- | ---: | ---: |
| 1,000 | Original | 0.734 / 0.836 | 1.082 / 1.156 |
| 1,000 | Read precheck | 0.672 / 0.836 | 1.565 / 1.839 |
| 10,000 | Original | 2.886 / 3.043 | 3.288 / 3.558 |
| 10,000 | Read precheck | 2.635 / 2.744 | 3.728 / 4.027 |
| 100,000 | Original | 23.677 / 24.293 | 23.874 / 24.512 |
| 100,000 | Read precheck | 21.806 / 22.757 | 24.521 / 25.136 |

At 100k observations, the quiet child breaks down as follows. These are separate timing distributions.

| Measurement | Original | Read precheck |
| :--- | ---: | ---: |
| Store schema setup | 0.702 / 0.835 | 0.685 / 0.848 |
| ActiveDelivery schema setup | 0.510 / 0.713 | 0.487 / 0.679 |
| Timed quiet API poll | 23.677 / 24.293 | 21.806 / 22.757 |
| Whole subprocess | 88.676 / 92.912 | 86.894 / 89.706 |

All 126 subprocesses per arm returned the expected quiet result or acknowledged the changed revision. Both variants use the same setup path. The precheck changes `pending()`; the constructors still use their existing write transactions.

## Correctness and evidence

- A quiet poll completed while a separate connection held the SQLite write transaction.
- An update committed after the quiet read appeared on the next poll. The quiet result is valid for the earlier snapshot, and there is no watermark that would discard the update.
- An acknowledgement or a newer read between a positive probe and the write recheck cleared the correction. A newer publication between those points returned the newer head and invalidated the superseded token.
- Two concurrent positive probes returned the same offer token. Exactly one acknowledgement advanced the observation. The existing witnesses also checked pin exclusion, partial frames, oversized bodies, retry and session isolation.

Run from an integrated source checkout with `portable/active_delivery.py`:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.research.correction_scale.api_read_gate --output /tmp/gb-api-read-gate-new
```

The runner also accepts `--commit` and `--expected-sha256` for a recorded module. The raw arm receipts and calculated distributions are in [receipts](receipts). The previous contention controls and exploratory failure remain there. This experiment uses synthetic fixtures and local API calls.
