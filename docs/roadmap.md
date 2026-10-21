# Build roadmap

Reviewed 20 October 2026. This is a sequence of experiments, not release dates or
claims of completed integration. The first use case is keeping shared text canonical.

| Stage | Evidence required | State |
| --- | --- | --- |
| Lossless save planning | Preserve Unicode, whitespace and complete bodies; interpret local edits and reject ambiguous metadata/duplicate changes. | Experimental implementation; tested. |
| Single-block storage | Check expected revision and hash under a lock; preserve history, reject stale writers, refuse corrupt or uncertain states. | Isolated adapter; tested. |
| Coordinated document save | Commit local prose plus one block without acknowledged partial success; recover interruption and retry without duplicate versions. | Next engine experiment. |
| Native file reads | A mounted folder serves resolved bytes to independent ordinary readers; reopen observes source changes; offsets, file sizes and cache behavior are checked. | Unbuilt. |
| Ordinary editor saves | Support a documented editor/save pattern, including temporary-file replacement and conflict/crash cases. | Unbuilt. |
| Portable connected copies | Readable export, explicit detach/fork/pin, clean reconnect and preservation of dirty local edits. | Detached export only is prototyped. |
| Remote interoperability | Selected addressing/transport, authenticated conditional updates, two independent implementations and failure fixtures. | Exploratory; transport undecided. |
| Agent context integration | Observe actual delivered versions, append corrections without rewriting earlier messages, verify delivery separately from use. | Existing local notices; new integration design remains open. |

## Next engine experiment

Use an exclusive temporary store, two documents referencing one live block and a third
document pinned to the initial revision. Resolve them and retain trusted bases. Edit
local prose and the block in one document, then commit through a transaction coordinator.
Re-resolve the second document to observe the successor and the pinned document to
observe the original.

Race stale writers: require one winner and one recoverable conflict. Unchanged saves
and local-only edits must not create block versions. Interrupt at each durable-write
boundary, restart and retry; require an identifiable before/after outcome and no duplicate
successor. A call to `store.supersede()` followed by a separate document write is not
a coordinated transaction. Readers must share the same authoritative commit discipline.

## Filesystem experiment

Prove ordinary reads before promising writes. A native macOS FSKit spike is a platform
candidate, with SDK/runtime compatibility, signing, registration and mounting still to
verify. Keep platform choice separate from the portable block semantics.

After read/cache behavior is observed, support one real editor save pattern and test
rename, truncation, partial writes, stale views and recovery. An arbitrary quiet interval
does not establish a completed save.

## Protocol exploration

Compare addressing, resolution, authority and transport options against the same
small fixture set. HTTP conditional semantics are one candidate. Start with exact UTF-8
text and one source update per operation. Do not promise atomic saves across independent
authorities. Progress toward a protocol through independent implementations and pilots;
possible standards work follows interoperability evidence.
