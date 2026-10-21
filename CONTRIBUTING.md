# Contributing

Global Blocks is an early implementation and design investigation. The most useful
reviews currently concern the boundary between a readable document and shared,
versioned text: save semantics, failure recovery, source authority and interoperability.
See the [working design](docs/design.md) and [roadmap](docs/roadmap.md).

## Reproduce the filesystem checks

Use Python 3.11+ on macOS or Linux. From the repository root:

```sh
cd plugins/global-blocks/filesystem
python3 -m unittest -v test_snapshot test_store test_store_adversarial
python3 adversarial_review.py
```

The suites create isolated temporary stores and require no third-party Python packages.
`store.py` requires an explicitly selected `GLOBAL_BLOCKS_HOME` before import. Keep this
experiment away from personal/production stores: it is not integrated with the existing
plugin's notification or document-transaction paths.

For the earlier storage/portal/hook walkthrough, run `python3 sandbox.py` from the root.
Its MCP transport is stubbed, and its cross-boundary scene deliberately demonstrates
missing delivery. It is not a network or mount test.

## Scope of a change

- State whether a behavior is observed, proposed or not implemented.
- Preserve exact text in the filesystem experiment; reject ambiguous saves explicitly.
- Include the base revision in write reasoning, not just a content hash.
- Keep source authentication and authorization separate from integrity checks.
- Treat correction delivery and a model acting on it as separate evidence.
- Keep transport-specific assumptions out of the portable block contract until selected.

Useful failure cases include interrupted saves, stale writers, duplicate occurrences,
metadata damage, unreachable/denied sources and retries after uncertain completion.
Document the command, platform, expected result and observed result when reporting one.

The repository also contains the existing Claude Code plugin and a development VS Code
preview. Changes to their behavior should identify that scope explicitly. The plugin's
current display/contract pipeline is not a lossless canonical editing mechanism.
