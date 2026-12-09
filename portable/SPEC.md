# Global Blocks filesystem proposal

Working draft · 8 December 2026

A file can contain a reference to a passage whose text and history live elsewhere. A program that opens the file through a managed filesystem receives a complete document. A person can still read a copy on a computer that has never heard of Global Blocks.

## Identity and placement

- A block ID identifies one canonical history. A revision identifies an immutable entry in that history. A live reference follows the designated head. A pin selects one revision.
- A document stores its own prose and ordered reference occurrences. A block can occur twice in a document. Editing prose changes the document. Editing a live block changes its source. Removing one occurrence removes the reference from that document.
- Lines and byte offsets are coordinates in a particular rendering. A line number changes when someone inserts a paragraph above it. For a durable address, pair a document identity with an occurrence identity. A document's revision records its layout. Reproducing exactly what a reader saw also requires the resolved block revisions.
- A normal search reads the projected bytes. Searching two files containing the same block produces two matches. Searching each canonical block once and listing its known occurrences is a separate index query. An occurrence list is scoped to locations the resolver knows and the caller can see.

## Opening a file

1. Select one consistent document layout and one revision for each live block from the locally available heads. Repeated references to the same head agree.
2. Assemble the document, or reuse a rendering keyed by document revision and resolved block revisions. Return stable bytes, length and offsets for that open handle.
3. The next open can observe a newer head. Offline reads use the last locally available revision. A strict online freshness mode would require checking a remote authority and specifying timeout behavior.
4. Ordinary reads, searches and previews must leave canonical content and history untouched. Synchronization can fetch heads in the background. A filesystem cannot promise to refresh an application that keeps its own buffer open.

## Saving a document

The filesystem needs the exact document layout, block revisions, occurrence boundaries and bytes delivered to the editor. Those form the **base**. If you opened “Thursday”, someone else published “Friday”, and you saved “Monday”, your edit started from “Thursday”. Comparing your buffer only with today's “Friday” would lose that fact.

- Route a local prose change to the document. Route an edit inside a live occurrence to its block. Reject edits that ambiguously cross a boundary, modify a pin, or give duplicate occurrences inconsistent new values. Preserve the submitted bytes for recovery.
- Check the document layout and the revisions of blocks being changed. An unrelated live block advancing must not cause a prose save to put old text back. Publish all accepted changes in one local transaction. A retry of the same save returns the original result.
- Two edits based on v7 may both deserve to survive. If the first publishes v8, the second save must retain its proposal and v7 base for review. A merge can produce v9. The author's identity and wall clock aid provenance. Neither establishes which edit wins.
- Native adapters must associate ordinary editor saves with the right base even when the editor closes the read handle, writes a temporary file and renames it over the destination. If the base cannot be established safely, preserve the proposed bytes and surface the ambiguity. The first adapter proof is intentionally read-only.

## Copies, backup and reconnection

| Action | Bytes leaving the managed folder | Result |
| --- | --- | --- |
| Ordinary copy | Exactly the bytes a normal reader sees | Readable offline. Reconnection is possible only if sufficient identity and placement information survives. |
| Connected export | Full text plus block and occurrence identity, base revision, digest and source locator | A compatible resolver can verify the base, check access and offer to reconnect. An address never grants permission. |
| Detached export | Rendered prose alone | Portable text with all Global Blocks metadata removed. |
| Repository backup | Readable files, layout and identity metadata, every required pinned base, and edited copies | Restore offline. Include additional history explicitly. Freeze a consistent revision set before streaming files to an archive. |

A read operation cannot reliably tell whether its caller is a viewer, a ZIP program or a share dialog. Pick a documented default representation for ordinary copies. Offer explicit export when the recipient needs different bytes. Text-format envelopes are visible in source. Formats with embedded metadata require their own round-trip tests. A sidecar must travel with its file.

On reconnect, first verify the exported base against a trusted revision. Compare the local bytes and the current head to that base. A clean local copy can follow the new head. An edited local copy with an unchanged head can propose a conditional write. If both changed, preserve base, remote and local bytes, then merge or ask for review. A missing base or missing authority leaves a readable local copy. A digest inside a shared ZIP establishes internal consistency only.

## Protocol and clients

An interoperable resolver needs a way to locate a source, obtain an authorized head and immutable revision, submit a change conditional on a base, distinguish conflicts from transport failures, and retry without duplicate publication. Two independent clients and a disconnection test are the acceptance test for this claim. The wire format, federation rules, authorship credentials and trust policy are open design work.

Git is a candidate store and transport. Immutable objects, ancestry and conditional reference updates fit block revision history. Git alone does not identify the edited occurrence in an editor buffer or reconcile a save spanning independent authorities. The first experiment uses SQLite for a single-authority local transaction. Keep store-specific addresses outside the portable identity contract.

A native inspector can show history, provenance, conflicts and known occurrences. The same information should be discoverable through ordinary files or stable addresses. The agent integration can remember the revisions actually supplied to an active context and deliver concise corrections when they change. Blockify can later suggest shared facts for human or policy review. Similar wording alone is insufficient evidence of common ownership or update intent.

## Implementation and release sequence

| Gate | Required observation |
| --- | --- |
| Local save | One edit advances a block once. Two live documents refresh, a pin holds, and stale or ambiguous saves preserve the caller's proposal. |
| Linux read mount | Unmodified programs can read and grep a mounted file. An old descriptor stays coherent while a fresh open observes the new head. |
| Writable mount | Two real editors with distinct save strategies pass local-only, block-only, mixed, concurrent and interrupted saves. A failed save leaves recoverable bytes. |
| Portable offline round trip | An ordinary copy and a repository backup open without the extension. A dirty copy returns after a competing edit. Both proposals survive. |
| Two machines | Independent local caches converge under authorized updates, disconnection, retries and revocation. |
| Native distribution | A clean macOS, Linux and Windows machine can install, open a sample folder, exit and uninstall. Verify each platform on its own OS. |
| Agent value | Measure total model input for a repeated-fact maintenance task, including metadata and corrections. Confirm stale instructions disappear from the edited files and the next active request receives the right correction. |

Start with UTF-8 text and Markdown. Defer arbitrary binary formats, nested references, automatic repository-wide conversion and distributed transactions until the basic read, edit and reconnect contracts hold.

## Implementation checkpoint · Writable Linux mount and HTTPS mirror

The read-only projections remain available for search, publication and export. A separate opt-in Linux editing mount adds a document-base marker above the existing connected text. Its value binds the document identity, layout revision and rendered bytes. Reads compute it without writing history. On save the store checks the submitted marker against a trusted base, then applies the ordinary conditional transaction. A retry of identical bytes can replay its receipt. Source authority and authorization must be established separately from this marker.

The editing mount accepts a complete buffer written in place and a closed temporary file renamed over a managed document. An unverifiable direct save or rename returns a filesystem error and retains the submitted file in a private recovery directory. Ordinary opens keep their own snapshot. The first implementation supports an existing flat set of documents and an explicit recovery directory. Long-lived editor sessions that retain an older header may need to reopen after a successful save. Applications that backup-rename the managed document itself, save by memory mapping, or strip the base marker still require separate support.

The hosted trial uses an explicitly selected HTTPS Gist as a read authority. The client verifies the identity, revision, predecessor digest and agreement between the hosted record and the downloadable document. It publishes the accepted local head and download within one local transaction. A polling resolver can refresh this mirror independently of file reads. A disconnected reader keeps a labeled last-known revision. A separately downloaded file retains its bytes until the owner chooses to refresh it. An edited copy can be compared to the trusted base and current head for review. Credentials for the publishing service stay outside the document. The trial uses GitHub's ordinary publisher and a linear history. Multi-writer remote publish, cross-authority discovery, revocation, and a provider-neutral wire format remain open.

A writing agent may consult the same local store. The optional write reminder suggests an existing block or raises the question of shared ownership for a changing fact. The author or an explicitly delegated decision policy chooses live, pinned or local. Block creation, matching an existing source, and applying a revision correction to an already active context are distinct decisions.
