# Global Blocks

**Reusable components for text.**

Global Blocks explores a filesystem and internet protocol for keeping shared text
connected to its canonical source. A passage gets a stable identity and version
history; documents can reuse it by reference instead of maintaining separate copies.
It applies a familiar component/reference model to text that changes.

Agent memory is the motivating use case. Facts, decisions and instructions get copied
into files, summaries and conversations. When a source changes, those copies can keep
guiding work. Agents amplify an existing maintenance problem. The same mechanism could
also serve human documents, policies, project briefs and other shared text.

**Try the standalone filesystem prototype.** One edit updates two live documents, a
pinned document keeps its original text, and an offline conflict retains both changes.
The local engine and demo run with Python's standard library. Linux FUSE adapters demonstrate ordinary reads and conditional editor saves. An HTTPS mirror updates local files from a hosted source. [Quickstart](portable/README.md)
· [Updated specification](portable/SPEC.md) · [Engineering log](portable/BUILD-LOG.md)

## The intended experience

Two documents reference the same launch-date block. In the proposed filesystem,
opening either document would show the resolved text through an ordinary file read.
An authorized save inside that block would create a new revision at its source;
reopening the other live document would resolve that revision. Local prose would stay
local. A pinned reference would keep its selected version.

This is the shift being explored: make resolution and versioned saves part of the
filesystem, so editors and agents can use normal reads and writes. A common protocol
could extend source resolution across machines and organizations.

An agent needs one additional layer for text it has already consumed: track the block
versions it received and append a correction or diff to a later request. Earlier
messages stay unchanged. Updating a file does not retroactively update a model's context.

Here, **canonical means a designated source**, not a guarantee that its content is true.

## What is here

| Layer | Current state |
| --- | --- |
| [Claude Code plugin](plugins/global-blocks/SKILL.md) | Local blocks, versions, integrity checks, read-time expansion and correction notices through harness hooks. |
| [Filesystem experiment](plugins/global-blocks/filesystem/README.md) | Lossless readable snapshots, save planning, and a single-block conditional commit adapter; 24 tests plus 4 separate adversarial checks passed on 20 October. |
| [Standalone filesystem](portable/README.md) | Local transactional engine, working-copy publishing, offline archive and Linux read and edit mounts. |
| Internet protocol | A read-side HTTPS Gist trial verifies local refresh, disconnected reads and offline copies. Provider-neutral remote writes remain open. |

The plugin is the earlier implementation. Its display expansion and contraction are
**not** the new lossless save path: display can be truncated, and contracting a displayed
body back to an ID does not save edits to that body as a block revision.

## Start here

- [Design and current considerations](docs/design.md): identity, revisions, ordinary
  files, offline behavior, agent context and authority.
- [Build roadmap](docs/roadmap.md): the next experiments and the evidence each requires.
- [Two-page overview](docs/global-blocks-overview.pdf): a short, shareable concept note.
- [Contributing](CONTRIBUTING.md): reproducible checks and useful areas for review.
- [Verification record](docs/verification-2026-10-20.md): commands, results and limits.

## Try the local experiments

Python 3.11+ on macOS or Linux; these commands need no extra Python packages.
From the repository root:

```sh
cd plugins/global-blocks/filesystem
python3 -m unittest -v test_snapshot test_store test_store_adversarial
python3 adversarial_review.py
```

These suites use temporary stores. They demonstrate save planning and single-block
storage behavior, not an end-to-end filesystem. Their code is experimental and should
not be pointed at a personal or production block store.

For a walkthrough of the earlier plugin mechanisms, from the repository root:

```sh
python3 sandbox.py
```

The sandbox calls the real local storage functions and hook handlers with a stubbed MCP
transport. It also shows the missing cross-organization correction-delivery leg.
It does not demonstrate a network protocol or native filesystem.

## Install the existing Claude Code plugin

```sh
claude plugin marketplace add Playful-Sincerity/global-blocks
claude plugin install global-blocks@playful-sincerity
```

Reload or restart the session after installation. See the [plugin guide](plugins/global-blocks/SKILL.md)
for its six tools, hooks and limitations. Installation does not mount a filesystem.
The [VS Code preview](plugins/global-blocks/viewer/README.md) is a separate, read-only
development extension; it does not currently verify body hashes.

## Important boundaries

- Source identity, revision identity and content hashes serve different purposes.
  Current origin labels are not authenticated, and existing plugin updates have no
  per-origin authorization. Store write access is powerful.
- The current correction ledger records reads and other harness events; it does not
  establish exactly what remains in an active model context or whether a correction
  was applied.
- Offline refresh, coordinated crash-safe document saves, remote permissions and
  independent interoperability remain work ahead. HTTP is one transport candidate.
- The existing trust/confidence tools are an earlier application layer. They are not
  a settled requirement for a general canonical-text protocol.

Text transclusion has a long history, including Ted Nelson's work and MediaWiki.
This project does not claim to invent reuse by reference. The current investigation
is how that model could work through ordinary files, portable copies and corrections
for already-consumed agent context.

[Changelog](CHANGELOG.md) · [Earlier hackathon presentation](deck.html)
(historical framing) · [Apache-2.0](LICENSE)

From [Playful Sincerity](https://playfulsincerity.org).
