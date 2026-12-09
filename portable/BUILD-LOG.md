# Global Blocks engineering log

## 9 December 2026 · Does a changed fact reach the person using it?

One Luna publisher chose a new dispatch code. Two live readers used it on their next ordinary wake and a third reader kept the historical code. All four had independent sessions, shared one block store and exchanged no messages. The configured hook recognized an ordinary mapped Markdown read. A subscription from a known read can persist across compaction; exact membership in the model's attention is unobservable. [Native four-agent trial and receipts](research/active_delivery/README.md)

In a separate sustained trial, two Luna writers handled 176 dispatch tickets apiece. They could both reread current sources. Each preserved the correct policy on every submitted ticket. The writer receiving corrections used a new source value five times without rereading it. It also used more gross tokens over the full run. [Full comparison, source changes and raw evidence](research/benchmark/README.md#continuous-use-after-a-source-changes)

![Cumulative correct solutions and model usage on the same synthetic ticket queue](research/benchmark/continuous-tickets.png)

The scheduled authoring study answered a different question. Three agents had to choose how to write a passage *before* its source changed. None left the three tracked passages live, so every workflow needed editorial maintenance on both revisions. When the editor made the same live, pinned and plain actions explicit for everyone in two other cohorts, writers successfully established and retained links, even without an advisory. The next product question is whether ordinary authors adopt links in their own projects and how often suggestions interrupt them. [Scheduled authoring](research/longitudinal/RESULTS.md) · [Equal-options comparison](research/longitudinal/MATCHED-RESULTS.md) · [Original request checklist](ACCEPTANCE.md)

## 8 December 2026 · Looking up a source before an agent writes

Five Markdown files began with a simple question: which of these facts should change when the Lantern team moves its deadline? A real agent kept the venue’s identical sentence, the negated sentence and an unrelated note local. The hook found the source of a paraphrased brief. The first attempt exposed an ambiguous marker instruction and an archive edit that missed the existing text. With the exact edit target and marker layout, a second session wrote the live brief and pinned archive. We clarified the hook wording. Replaying their saved bytes on a Linux mount and advancing Thursday to Friday changed only the live brief. The native agent ran on ordinary temporary files; the mount replay ran offline. [Native trial](research/prewrite_trial.py) · [Before and after](research/prewrite_managed_receipt.json) · [Remaining acceptance tests](ACCEPTANCE.md)

## 8 December 2026 · Mounted writes, an internet source and authoring agents

[Open the visual record of the hosted and agent trials](evidence/connected-files.html).

A fictional observatory moved its opening from Thursday to Friday. A real HTTPS publisher changed the source. A background resolver fetched the update and an unmodified Linux reader reopened Friday. The Mac mirror also resolved Friday. An already-open reader kept Thursday, as did a separately downloaded file. Disconnecting networking at the container level returned a labeled v1 cache. A downloaded copy edited to Monday retained its text and compared against both Thursday and Friday.

~~~mermaid
flowchart LR
    V1["HTTPS v1 · Thursday"] --> D["Downloaded Markdown · Thursday"]
    V1 --> C["Disconnected reader · last known Thursday"]
    V1 --> V2["HTTPS v2 · Friday"]
    V2 --> W["Background resolver"]
    W --> M["Mounted file on reopen · Friday"]
    D --> E["Local edit · Monday"]
    E --> R["Review Thursday / Friday / Monday"]
    V2 --> R
~~~

| Question | Observed result |
| --- | --- |
| Can an ordinary editor publish directly through the mount? | GNU ed updated an existing file in place. GNU sed replaced a file via rename. Both advanced the same shared block. An exact retry did not advance it twice. |
| What if a save arrives with the wrong base? | A stale rename and a direct write without a base returned errors. Exact submitted bytes survived cleanup in the private recovery directory. |
| What can run directly on a Mac? | System Vim replaced the inode of a local working copy. Explicit publish updated a second live document. The native FSKit extension remains a separate deliverable. [Host report](research/platform-validation.md). |
| Can a model choose different relationships for identical text? | A bounded writing agent used its actual write reminder and three Jev choices. Updating the source changed the live visitor guide. Signed minutes and independent dialogue retained Thursday. [Recorded actions](evidence/decision-actions.json). |
| Is source matching the same as deciding to share? | In ten synthetic cases the lexical shortlist found three of four valid existing sources. Jev matched all three retrieved positives, an exact baseline matched two. Both got eight of ten final suggestions right. [Per-case results](research/blockify.md). |

**Buried context.** In 12 code-writing trials, Sol recalled the correct value in every case and included the block ID in none. A separate writing trial offered plain text and a live reference as actual authoring options. In a two-by-two comparison of near versus buried placement and retrieved versus placebo reminders, each cell passed 2/2. The dispatcher wrote the chosen parts to real temporary stores. In all eight, a subsequent source update changed the schedule and preserved an independently owned sentence. These prompts explicitly taught the authoring options and described a maintained brief. Roughly 5,800 user-input tokens and two fixtures per condition leave natural reuse rates in a large digital core unresolved. [Code-writing receipts](research/context_receipt.json) · [Authoring receipts](research/context_authoring_receipt.json).

The synthetic source was hosted as an unlisted Gist with the owner's approval. Publication used GitHub's existing credentials. Consumers used anonymous HTTPS. A publisher-independent remote conditional write remains future work. Ordinary readers need no agent plugin.

### Product decisions to review next

1. Choose the default export representation. Plain copies are easy to read everywhere. Connected copies carry enough information for later review. Try both with people sharing a real project brief.
2. Decide where pending proposals belong and how people discover them after an editor reports a save error. The prototype retains bytes in an owner-only folder.
3. Decide how much authority to delegate to Blockify. Start with suggestions on ambiguous ownership, an explicit creation action and a preview of every occurrence that would follow the source.
4. Decide which native installer comes first. The portable core and the writable Linux mount have separate acceptance tests. A macOS FSKit or Windows WinFsp release still needs installation, normal editor saves, recovery and uninstall on that host.

## 8 December 2026 · First standalone filesystem slice

**Question.** Can a shared passage remain canonical while ordinary programs see a normal file and disconnected edits stay recoverable?

~~~mermaid
flowchart LR
    S["Canonical block · Thursday → Friday"] --> N["Meeting notes · Friday"]
    S --> B["Project brief · Friday"]
    P["Pinned revision · Thursday"] --> M["Approved minutes · Thursday"]
    B0["Earlier brief · Thursday"] --> O["Offline edit · Monday"]
    O --> R["Review base, published text and proposal"]
    S --> R
~~~

![Demo output showing two updated documents, one pinned document and a retained offline proposal](evidence/first-run.png)

### What we observed

| Work | Evidence |
| --- | --- |
| Storage and saves | A single SQLite transaction commits a prose change, one block change and a retry receipt. A forced process exit rolled back both changes. Two competing writers produced one winner. Reopening a pin preserved its old body. |
| Stable bytes | Earlier draft output minted new occurrence IDs on every render. Persisting occurrence IDs made repeated reads byte-identical. Adding local prose preserves the identity of both occurrences of a repeated block. |
| Linux mount | A disposable Debian arm64 container mounted two real FUSE filesystems. Independent `cat`, `grep` and `cp` calls saw the expected bytes. Reopening after a shrink returned the new head. A held descriptor could still read its old tail beyond the new EOF. Connected copies retained distinct v1 and v2 metadata after unmount. |
| Editors | Vim and ed each changed a separate Markdown working copy made from a common base. Explicitly publishing the first advanced the canonical block. Publishing the other returned a conflict and left its bytes intact. Retrying the first replayed the receipt. [Repeat the editor trial](editor_trial.py). |
| Offline review | Read-back from a ZIP after removing the source directory preserved exact UTF-8, CRLF, original bases, dirty copies and included history. A detached Markdown file opened independently. |
| Whole-store restore | A private ZIP captured readable documents and the SQLite store, including uncheckpointed WAL contents. Restoring the database image recovered IDs, current and pinned revisions, history and save receipts. Changes arriving after the freeze stayed outside that backup. |
| Git comparison | Two real Git commits shared one parent. An expected-old-value update published the first. Git rejected the stale second update while an explicit proposal ref kept its content reachable. This establishes a viable history primitive. The storage trial still uses SQLite to bind the document, block and retry receipt in one transaction. [Repeat the Git trial](git_trial.py). |

The three Sol work lanes covered the engine and offline edit path, the OS adapter, and independent validation and archival. Integration combined those paths into the runnable demo. The work started at `fe3bb83` on an isolated branch. The demo generates its visual log from successful assertions against the store and the opened review archive.

### What scales with the number of documents

The fixture used the same 1,230-byte block in 1, 32 and 256 documents. One source edit changed one head, inserted one revision and recorded one receipt at every size. It updated zero document rows. All newly rendered documents resolved the new revision. Every already-exported ordinary copy stayed frozen.

| Documents | Plain bytes across all files | Connected bytes across all files | Median time to reopen all connected files |
| ---: | ---: | ---: | ---: |
| 1 | 1,267 | 1,557 | 0.11 ms |
| 32 | 40,544 | 49,824 | 3.10 ms |
| 256 | 324,352 | 398,592 | 26.81 ms |

Seven warm samples from one macOS arm64 run, one SQLite transaction per reopen. A separate run took about 375 ms for 256 opens, illustrating the variability of host timings. These measurements exclude filesystem callbacks, network checks and editor caching. The 290-byte metadata cost is per occurrence in this fixture. Re-reading the entire collection repeats the body regardless of how efficiently the canonical write was stored. [Raw timings and row changes](evidence/macos-fanout.json).

The first performance work should measure metadata lookups and repeated reads in a real editor. The mount now resolves ordinary names directly. It still renders the body for a path size check, holds complete bytes per open handle and scans IDs for unusually long hashed filenames. A cache keyed by document layout revision and resolved block revisions can reuse work while preserving each open handle's view.

### What the token experiment actually measures

For a separate 256-document fixture, a full plain reread encoded to 58,368 tokens with `o200k_base`. The connected form encoded to 93,323. For a reader already holding those documents and the occurrence mapping, one 47-token correction reproduced the new plain text byte for byte. Keeping the previous plain payloads plus that correction totaled 58,415 tokens. This establishes the size of an incremental update under explicit assumptions. Real agent comprehension, request construction, eviction, caching and billing need a separate experiment. The tokenizer is an optional experiment dependency. [Payload hashes and counts](evidence/context-payloads.json) · [Experiment](token_trial.py).

### Decisions for product review

1. **What travels when someone drags a file out?** The prototype has a plain mount by default and a connected mount for copies carrying inline provenance. For the first product, test a connected default in Markdown with a clearly labeled **Copy plain text** action. Compare what users see in a source editor, in a rendered preview and on a recipient's unconfigured computer.
2. **What does a conflict feel like?** Keep the published head and the complete local proposal. The prototype offers manual three-version review. The next editor trial should determine where to show that proposal, how to signal an unsuccessful save and how to keep both copies after the editor closes.
3. **Which native download ships first?** Use Linux as the reproducible reference. Prioritize macOS for a human desktop demo, then Windows. Native acceptance includes Finder or Explorer, an actual editor save, upgrade and uninstall on a clean machine. Apple documents its FSKit integration and Windows has WinFsp. [Apple FSKit sample](https://developer.apple.com/documentation/fskit/building-a-passthrough-file-system) · [WinFsp tutorial](https://winfsp.dev/doc/WinFsp-Tutorial/).
4. **When does a repeated sentence become a shared block?** Start with an explicit author decision. Later, Blockify can identify candidates and explain the effect of linking them. Test independent facts that happen to share identical wording alongside examples that should update together.

### Next implementation gate

Capture in-place save and temp-file-plus-rename behavior from two unmodified editors on a writable Linux test mount. Bind the new bytes to the exact editing base. Exercise concurrent buffers, delete, truncate, interrupted close and retry. Require a recoverable proposal whenever attribution is ambiguous. Then carry the same contract into a native desktop adapter.

After that gate, build a two-machine resolver with identity, read/write authority, conditional publication and durable offline proposals. Defer automatic agent corrections until the filesystem path is stable. Measure total request tokens and update delivery for real tasks before claiming reduced spend.

The CI workflow covers the portable suite on macOS, Windows and Ubuntu and the actual mount on Ubuntu. Hosted execution requires running the workflow on GitHub. Local Docker results exercise the Linux guest. [Docker FUSE device and capability guidance](https://docs.docker.com/engine/containers/run/).
