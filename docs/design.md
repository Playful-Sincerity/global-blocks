# Global Blocks: working design

Reviewed 20 October 2026. This describes the intended system and current design
considerations. It is not a finalized wire format or a claim that the filesystem
and internet protocol already exist. See [implementation status](#implementation-status).

## The basic model

A block is a reusable unit of text with a stable identity and a version history.
Documents can compose local prose and references to blocks. The aim is to give text
the component/reference behavior familiar from design tools and programming.

Agent memory is the first motivation: copied facts and decisions can outlive their
source's validity. A correction needs to reach future file readers and, separately,
agents that have already consumed an earlier version. Human documents have the same
source-maintenance problem even without an agent.

Canonical means the designated source. It does not establish truth, ownership or
permission to edit. Choosing which passages should share future edits is a judgment;
identical wording alone does not establish that two passages should be one block.
Automatic block selection remains exploratory.

## Identity, revision and authority

| Concept | Proposed role | Current boundary |
| --- | --- | --- |
| Block identity | Persists while content changes. | Local IDs and a local resolver exist; global identity and discovery are open. |
| Revision | Identifies a particular immutable version. | Local version history exists; the interoperable revision format is undecided. |
| Content digest | Checks exact bytes against a commitment. | Local checks exist; hashes do not authenticate an origin. |
| Authority | Determines the current revision and who may publish updates. | Current origin strings are labels; remote ownership, delegation and authorization are unbuilt. |
| Live/pinned selector | Follows a source head or preserves a chosen revision. | Supported in parts of the local code; existing plugin tools disagree about pinned-ID syntax. |

Revision identity must be distinct from a content hash: A -> B -> A advances history
even when the final bytes repeat. The same content can also occur in independent blocks.
Forking would create a new identity and independent future history, optionally retaining
a link to its parent. The complete fork/export workflow is not implemented.

## Ordinary file reads and saves

The main change under investigation is moving resolution beneath the consuming
application. An editor or agent would read and save a normal path; a compatible
filesystem would handle the block references.

Keep four representations distinct:

1. **Stored composition:** local prose, block references and live/pinned selectors.
2. **Resolved view:** full readable text, a recorded revision set and a trusted base
   for interpreting later saves.
3. **Cache:** previously obtained revisions for offline use; cached does not mean current.
4. **Portable export:** readable text, optionally connection metadata and history.

A proposed open would check accessible live sources and assemble a resolved view.
If a source is unreachable, a last cached revision could be shown with freshness
marked unconfirmed. Without a cached revision, the block would be unavailable.
Checking several sources does not establish a globally simultaneous snapshot.
Refresh must preserve unsynced local edits.

A proposed save would compare against the resolved base. Authorized block edits would
create successor revisions; local prose edits would update only the composition.
Changed source revisions would produce a recoverable conflict rather than silently
overwriting another edit. Removing a reference would not delete its source block.

Editors can save through temporary files, renames, truncation or chunked writes.
The system needs a defined completion boundary, coordinated document/block commits,
and recovery before claiming reliable ordinary-editor writes. A watcher that rewrites
files later would provide eventual materialization; it would not establish resolution
at read time.

Compatible readers could show quiet block boundaries, source, version, history and
freshness. Filesystem bytes alone cannot force arbitrary editors to display those
affordances. Their metadata and presentation contract remains open.

## Connected copies and independence

The goal is a readable export with a choice of continued connection, a pinned revision,
an independent fork or detached plain text. Carrying history and carrying a source
connection are separate choices. Reconnection requires compatible software and source
access; it must reconcile edits before replacing content. Read access never implies
source write permission.

The prototype supports a whole-document detached export. Fine-grained detach, fork,
offline reconciliation and portable source discovery remain future work.

## Agent context

Filesystem resolution can remove special block-read/write calls from the consumer
interface. It cannot update text a model already processed.

The proposed client layer would record the block revisions actually delivered to a
model and append a versioned correction or diff to a later request when a live dependency
changes. Earlier messages remain unchanged. This preserves the earlier request prefix;
provider cache reuse still depends on the provider's cache rules.

Historical exposure, the active request, correction submission, delivery and application
are separate records. A transcript scan or a successful hook is not proof of all five.
The current plugin's read ledger and stale notices are useful earlier mechanisms,
not a verified manifest of active context. Pinned citations also need to retain their
historical meaning when a later source revision exists.

## Internet and interoperability

The goal is shared block identity and revision semantics across filesystems and
networked sources. **Transport is undecided.** HTTP conditional requests and existing
web versioning mechanisms are candidates to study; there is no selected HTTP profile.

Current considerations include identity resolution, source authority, authenticated
updates, exact-byte commitments, stale-write rejection, retry identity, offline states
and revocation. A bare local ID is not a remote locator. Access, authenticity and
ownership require explicit rules beyond a content hash.

The first network experiment should be narrow: exact UTF-8 text, flat composition and
one source update at a time. Cross-authority atomic saves, recursive inclusion,
binary/rich-format editing and executable-code composition are later possibilities.
Code would also need a compatible revision set for a build or run; it is not the first
adoption target.

Protocol adoption needs more than a specification: independently written clients and
servers, shared fixtures, failure tests in both directions and useful pilots outside
the authors' environment. A standards proposal would follow that evidence.

## Implementation status

- **Existing plugin:** local block storage and history, integrity checks, hook expansion
  and contraction, correction notices and confidence/trust tools. No remote transport
  or source authorization. Display expansion can truncate; contraction discards displayed
  bodies rather than committing their edits. The VS Code preview does not verify hashes.
- **Filesystem experiment:** `snapshot.py` preserves full readable text and plans saves;
  `store.py` compares expected version and hash under a lock and commits one block.
  The 24-test suite plus four separate snapshot adversarial checks passed on 20 October.
- **Still ahead:** coordinated document transactions/recovery, a mounted filesystem,
  validated editor save behavior, connected-copy reconciliation, remote authority and
  independent protocol interoperability. The storage experiment does not notify
  existing plugin clients and should remain isolated from production writers.

See the [experiment's detailed contract](../plugins/global-blocks/filesystem/README.md)
and [staged roadmap](roadmap.md).

## Related foundations

Reuse by reference and text transclusion predate this project. Figma components provide
a useful analogy; MediaWiki provides established transclusion behavior. Existing web
standards are background for evaluating transport and versioning, not a protocol decision.

- [Figma component fundamentals](https://help.figma.com/hc/en-us/articles/30984647753751-FD4B-Components-fundamentals)
- [MediaWiki transclusion](https://www.mediawiki.org/wiki/Transclusion/en)
- [HTTP conditional requests](https://www.rfc-editor.org/rfc/rfc9110.html#section-13)
- [WebDAV versioning model](https://www.rfc-editor.org/rfc/rfc3253.html#section-2.2)
