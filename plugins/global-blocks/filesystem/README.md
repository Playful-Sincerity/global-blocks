# Filesystem transclusion — validation workflow

Status, reviewed 2026-10-20: experimental save-contract and single-block storage prototypes. No filesystem mount or coordinated document transaction is implemented. This is a new lossless path; installed agent hooks are unchanged. Storage tests use explicitly isolated temporary stores, not the personal store.

See the repository's [working design](../../../docs/design.md) and
[roadmap](../../../docs/roadmap.md) for the current project framing.

## Behavior being built

Ordinary files expose complete block content with portable identity, version and provenance. An edit inside an occurrence creates a new canonical block version; local document prose stays local. Copies remain readable without a resolver. Connected copies may refresh when source access returns; detached copies remain ordinary text. Pinned copies preserve history. Agent notification is a later client capability.

## Run the first checkpoint

From this directory, with Python 3.11+ and no extra dependencies:

```sh
python3 -m unittest -v test_snapshot.py
python3 adversarial_review.py
```

Observed 2026-09-05: 13 unit tests and 4 independently authored adversarial checks pass. Reviewer reproduced adjacency bugs before the fix: neighboring prose could suppress a portal or accidentally pin it. Ambiguous contraction now rejects explicitly. This proves parsing and save planning only.

Observed 2026-10-02: `python3 -m unittest -q test_snapshot test_store test_store_adversarial` passed 24 tests. The two storage suites cover exact committed reads, single-block version/hash comparison, historical integrity refusal, and two-process conflicts. This establishes the storage seam, not a mounted filesystem, document transaction, remote authority, or agent delivery. The separate four-check snapshot adversarial script was not rerun today.

## Workflow and gates

| Stage | Build | Evidence required | Current status |
|---|---|---|---|
| 1. Lossless save contract | Full snapshot envelopes; compare trusted base with saved text; emit expected-version updates | Exact Unicode/whitespace/large-body preservation, ordinary prose edits, metadata failure, duplicate references, pinned behavior | First prototype verified |
| 2. Canonical single-block commit | Reuse resolver/integrity; compare version AND hash under existing lock; no-op on unchanged body | Two processes editing same base: one winner, one explicit conflict; corrupted history refused; preserve prior versions | Isolated prototype tested; production integration unverified |
| 3. Document transaction/recovery | Journal coordinated document + block change; recover interrupted save; reject unsupported multi-block transactions | Kill at each durable-write boundary; retry without duplicate versions; no partial success claims | Pending |
| 4. Native filesystem spike | Build native macOS FSKit managed folder over engine, then register/enable extension | Real ordinary read/write/atomic-rename from separate processes, no agent hooks; stable bytes per open; reopen observes latest | Pending |
| 5. Portable copies | Connected visible/hidden metadata and detached export; source resolution; offline reconciliation | Copy out readable, clean reconnect refreshes, dirty reconnect preserves edits, pinned copy stays pinned | Plain export only prototyped |
| 6. Remote protocol and clients | Locator, authenticated ownership and authorized updates, conditional writes, subscriptions | Independent implementations and real network evidence | Deferred |

At every stage: define one falsifiable result → build the smallest slice → run failure controls → independent review → capture receipt → create reviewable GitHub checkpoint → draft an engineering log with a visual → user reviews publication. Passing one stage never implies the next.

Native FSKit is a platform candidate for a spike after stages 2–3. Platform research found the framework and relevant APIs in the local macOS 26 SDK, but no sample build, signing, registration or mount has been verified. A file watcher is eventual materialization and must not be called read-time interception. An editor save can involve truncation, chunk writes and replacement by rename; neither individual writes nor an arbitrary quiet interval define a reliable transaction.

## Current API

- `encode(body, block_id, version, origin, mode="live")`: exact readable envelope using HTML comment metadata.
- `decode(document)`: parse full occurrences.
- `plan_save(base_document, edited_document)`: produce canonical document plus unique block updates with expected version/hash. It does not commit them.
- `plain_export(document)`: explicit detached text, preserving content; unsupported nested snapshots reject.
- `store.read_snapshot(block_id, version=None)`: exact committed UTF-8 content plus integrity verdict and version metadata; explicitly selected store required.
- `store.supersede(block_id, content, expected_version, expected_hash)`: compare-and-swap one block under the canonical lock; preserve earlier versions; refuse ambiguous recovery state. No document transaction or remote authorization.

Metadata contains a random occurrence token, ID, version, body hash, origin label and live/pinned mode. Framing is experimental, not a settled internet protocol. A hash is consistency evidence, not authentication. Source locator/access semantics remain to be designed.

## Known limitations and decisions still needed

- Caller must retain a trusted base snapshot and bind it to the open document. Caller-supplied base metadata is not authority to mutate a source.
- Duplicate live references must agree; editing one occurrence while leaving another unchanged currently rejects. Propagating one unambiguous edit across duplicates is a later improvement.
- Complete occurrence deletion removes a reference; ambiguous metadata stripping rejects. Explicit detach exists only as whole-document plain export.
- Pinned block edits reject until explicit unpin/detach is implemented.
- Bare IDs in surrounding prose pass through. A future renderer may interpret them as attachments; define attach semantics before integration. No claim of safe implicit attach is made.
- Reserved snapshot markers in surrounding prose and unsupported nested connected snapshots reject. Encoding support is text-only; rich formats are deferred.
- Single-block commit and store integrity checks exist in `store.py`. Access control, remote reconnect, filesystem interception, mount, change wake-up and coordinated crash-safe document transactions are not implemented here.
- Existing hook expansion is unsuitable: it truncates/normalizes display, and contraction discards edited bodies. Reuse grammar/resolver/integrity, not that lossy pipeline.
- Existing MCP supersede lacks expected-version comparison; current read picks the last version file rather than the exact metadata head. Resolve both in the shared storage seam before filesystem integration.

## 2026-10-02 design refinement and next experiment

Wisdom's priority is keeping shared text canonical through ordinary computer behavior. Special block-read and block-write calls leave the consumer interface; generic file reads and saves remain. Agent correction delivery is retained as a separate client responsibility. Code and arbitrary data are possible later extensions, not the first adoption target.

This section is a proposed build plan informed by three read-only reviewers. It does not establish an implemented protocol, mounted filesystem, automatic block selection or deployment.

### The representations

| Representation | Role |
|---|---|
| Stored document | Local prose plus explicit block occurrences, source identity, and live/pinned selector. Block bodies need not be duplicated here. |
| Resolved view | Complete readable text, a recorded block-version set, and a trusted base for interpreting later saves. |
| Snapshot cache | Previously obtained versions for offline fallback. A readable cached body does not establish current source state. |
| Portable export | Actual readable text, optionally connection metadata and history. It works without a resolver; reconnection requires compatible software and access. |
| Independent fork | New block identity and independent future versions, optionally linked to a parent version for provenance. |

Keeping history and keeping a source connection are independent export choices. Removing a reference never deletes the shared block. Canonical means the designated source version, not verified truth. A live source check records what was observed at that time, not a simultaneous global snapshot.

On open, check accessible live sources, assemble a coherent resolved view, and record the version set. Unreachable sources may use a last cached version marked unconfirmed. If no cached version exists, report unavailable. Do not overwrite unsynced block edits while refreshing. Compatible readers can show boundaries, source, version and history; plain filesystem bytes cannot force arbitrary editors to render those affordances. Freshness status needs a visible text or sidecar/client presentation contract.

### Next engine gate: one coordinated shared-text save

Use a temporary exclusive store, two documents referencing one live block, and a third document pinned to its initial version. Reuse `snapshot.py`, `store.py`, the resolver and integrity primitives.

1. Resolve the three reference documents and retain trusted bases.
2. Edit both local prose and the shared block in one resolved document.
3. Commit the document and block through one transaction coordinator, preserving attempted bytes on conflict or failure.
4. Independently read the stored references and canonical versions. Re-resolve the second document to see the new block; the pinned document must retain the old version.
5. Race two stale writers and require one success plus one recoverable conflict. Save unchanged content and local prose alone without creating extra block versions.
6. Kill at each durable write boundary, restart and retry. Require an identifiable complete before/after outcome, no duplicate successor, and no acknowledged partial save.

Simply calling `store.supersede()` and then writing the document is not a transaction. Readers must honor the same coordinator or authoritative commit record; otherwise they can observe an intermediate state. Existing MCP paths do not yet share that transaction discipline. The first experiment must stay in an exclusive temporary store and cannot establish coexistence with production writers.

### Native filesystem gate

Begin with a read-only mounted-folder spike: independent ordinary readers must see complete resolved text without hooks. Change the source, reopen, and observe the refreshed bytes. Keep an old reader active while another opens the file; test chunked reads, file size, offsets and cache behavior before promising stable bytes per open.

Only after that evidence, support one documented ordinary editor/save pattern. Test temporary sibling plus rename, truncate/chunk writes, completion boundaries, metadata damage, duplicate occurrences, stale local-only saves and crash recovery. A quiet interval does not establish a completed save. A materializing watcher is a distinct implementation with eventual refresh, not read-time interception.

Historical platform observation on 2026-10-02: macOS 26.6.2, selected SDK 27.0. New SDK cache APIs are marked macOS 27-only and cannot be assumed on the current OS. Older item-level lifecycle callbacks do not prove descriptor-level snapshot semantics. Build, registration/enablement, mount, reads and saves are separate evidence gates. See [Apple's passthrough sample](https://developer.apple.com/documentation/fskit/building-a-passthrough-file-system) and [cache handler documentation](https://developer.apple.com/documentation/fskit/fsvolume/datacachehandler).

### Internet profile and adoption gate

Transport remains undecided. One candidate is an experimental profile over HTTPS, using existing conditional reads and conditional writes from [HTTP Semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-13). [WebDAV versioning](https://www.rfc-editor.org/rfc/rfc3253.html#section-2.2) already distinguishes mutable resources, immutable versions and history; this review does not establish novelty.

Any candidate profile needs stable block identity, an authority/locator, separate immutable revision identity, exact-byte digest, live/pinned reads, authorized conditional commits and retry identity. A bare local block ID is not enough to locate a remote authority. Compare head revisions as well as content: A → B → A advances history even though the final bytes repeat. Source access, authenticity and ownership remain distinct from hashing.

Keep the first profile to exact UTF-8 text, flat composition, and one shared-block change per save. Do not imply atomic saves across independent remote authorities. Defer binary/rich-format editing, recursive inclusion, subscriptions and distributed transactions.

Adoption evidence: one useful managed folder → public experimental specification and fixtures → independently written client/server implementations tested in both directions → pilots with independent organizations → revised interoperability profile → possible standards submission. Matching implementations must preserve bytes, detect changed revisions, reject stale writes, retry without duplicate versions, and distinguish offline, denied and corrupt states. A specification document alone is not adoption.

### Agent client: unchanged history, appended correction

Keep earlier tool messages and the rendered request prefix unchanged. Deliver a new versioned correction at a subsequent request boundary. Do not re-resolve past transcript messages in place. An unchanged prefix permits cache reuse but does not guarantee a hit; [official OpenAI prompt-caching documentation](https://developers.openai.com/api/docs/guides/prompt-caching) describes prefix and breakpoint requirements.

Track distinct evidence:

- Historical exposure/dependency events, at occurrence and revision level.
- Actual text or ranges submitted in each request, with a context epoch.
- Correction prepared, submitted, and accepted by the harness/provider where observable.
- Independently observed use of the correction in a resulting artifact or action.

A normal filesystem read is not proof that all its bytes reached a model: generic tools can filter, truncate or transform them. The adapter needs ingestion receipts as well as resolver receipts, without requiring a special block-read tool. Subscription enrollment is not content exposure. Do not reduce all occurrences to the maximum version seen or suppress a retry merely because a notice was prepared/printed.

Compaction/resume carries a declared dependency manifest into a new context epoch. Historical exposure is retained; opaque provider compaction cannot prove which exact old passages survive. Pinned historical references remain deliberate; forks follow their own identities. Corrections are source data, not instructions granting new authority.

The first integration experiment: a real supported agent reads an ordinary resolved document, produces a small artifact from v1, then receives an appended v1 → v2 correction after a second process changes the source. Verify the next artifact uses v2 and that earlier submitted content is unchanged. Test no-change silence, failed delivery/retry, partial reads, multiple revisions, pinned/forked copies, unavailable source and compaction. Report cache telemetry only if exposed; acknowledgement alone does not prove application.

### Formation and later extensions

Inference proposes which passages should share future edits and where their boundaries belong. Text similarity alone does not establish shared intent. Initial selection remains reviewable suggestions, not automatic whole-filesystem conversion.

For a later executable-code experiment, start with whole-file blocks exposing pure code bytes and a locked dependency/version set. Current HTML-comment envelopes are not valid arbitrary source-code framing. Mid-run code replacement, binary edit mapping and compatibility across code revisions are separate problems.

## 2026-10-20 verification

From this directory, `python3 -m unittest -q test_snapshot test_store test_store_adversarial`
passed all 24 tests. The separate `python3 adversarial_review.py` passed four checks.
These remain isolated storage/save-planning results, not a filesystem or protocol test.
Transport is explicitly undecided; the earlier HTTPS starting recommendation is now
one candidate for evaluation. The code in this directory is unchanged in this checkpoint.
