# Try Global Blocks

A date appears in the meeting notes, the project brief and the approved minutes. Change it once. The notes and brief pick up Friday. The signed-off minutes still say Thursday. Bring back an offline copy that says Monday and inspect all three versions.

Review the verified features and remaining [acceptance tests](ACCEPTANCE.md), or inspect the [agent and filesystem benchmarks](research/benchmark/README.md) with raw observations and reproducible controls.

## Run the example

From the repository root or the extracted source ZIP, with Python 3.10 or newer:

```sh
python3 -m portable.demo global-blocks-example
```

On Windows, use `py -3` in place of `python3`. The command creates a fresh directory. Open **review.html** for the visual result, **brief-detached.md** for a plain Markdown file, or **review.zip** for the offline proposal, base and competing revision. Omit the directory argument for a temporary run. The demo and tests require only the Python standard library.

## Edit a copy yourself

Run the example first. These commands use its local SQLite store.

```sh
python3 -m portable.copy checkout global-blocks-example/blocks.sqlite brief.md my-brief
```

Open `my-brief/document.md` in any text editor. Change Friday inside the block, keep the surrounding metadata, and save. Publish the edited copy back to its original local store:

```sh
python3 -m portable.copy publish global-blocks-example/blocks.sqlite my-brief
python3 -m portable.copy inspect global-blocks-example/blocks.sqlite my-brief current
```

A stale overlapping edit returns a conflict. The working copy stays available. Use `inspect` with `base`, `proposal` or `current` to see the three versions. Make a fresh checkout to continue from the published revision. Treat the working-copy directory as private to its local user. Sharing a detached document or a review archive keeps the local publish receipt out of the share.

## Back up a whole store

```sh
python3 -m portable.backup global-blocks-example/blocks.sqlite private-backup.zip
```

The ZIP contains readable documents and a consistent SQLite image. Open `manifest.json` to map the portable filenames back to document IDs. To restore, extract `store.sqlite` into a fresh private directory and open that file as the store. This is an owner backup containing all private history, saved edit bases and receipts. Keep separately edited, unpublished working-copy directories alongside the backup if you need their pending changes. For sharing, use a detached export or a selected review archive.

## Read through a real filesystem

The Linux FUSE test creates a disposable store and mounts a folder inside a Linux container. Independent processes read, search and copy its files. While one reader stays open, the test advances a block through the store and opens a fresh reader. See the [mount instructions](linux/README.md).

## Repository map

| Location | Responsibility |
| --- | --- |
| [Engine](engine.py) | Typed local prose and references, immutable block versions, resolved reads, trusted edit bases and atomic saves |
| [Working copies](copy.py) | Explicit offline checkout, conditional publish and three-version inspection |
| [Whole-store backup](backup.py) | Consistent private SQLite image, history, local receipts and readable documents |
| [Archive](archive.py) | Readable UTF-8 files, exact original bases and optional history in a ZIP |
| [Linux adapter](linux/) | OS-facing mount and independent reader integration test |
| [Measurements](measure.py) | Repeatable fan-out, warm read and envelope cost experiment |
| [Protocol proposal](SPEC.md) | Identity, reads, saves, disconnected copies, authority and future clients |
| [Engineering log](BUILD-LOG.md) | Observed results, implementation choices and prioritized decisions |

The standalone prototype reuses the earlier snapshot parser and block ID grammar. It can run without a model, agent, network connection or Docker. The plugin in the full repository remains a separate client.

## Repeat the checks

```sh
python3 -m unittest portable.test_engine portable.test_archive portable.test_copy portable.test_backup
python3 -m portable.measure
```

The standard projections are read-only. An opt-in Linux editing mount supports in-place writes and closed temporary-file replacement. The working-copy CLI is also available on hosts without a mount. See the [Linux editing instructions](linux/README.md) and [agent workflow](AGENT-WORKFLOW.md).

## Hosted changes and downloaded copies

Use a Gist following the synthetic format in [the hosted resolver](hosted.py). An explicit refresh verifies the remote revision and updates a local mirror. The watch command refreshes periodically. A normal filesystem read never initiates a network request.

```sh
python -m portable.hosted pull GIST_ID mirror.sqlite
python -m portable.hosted watch GIST_ID mirror.sqlite --interval 60
python -m portable.hosted download GIST_ID mirror.sqlite --output downloaded.md
python -m portable.hosted inspect-download GIST_ID mirror.sqlite --input downloaded.md
```

Run the watcher in a separate terminal. Inspecting a downloaded file compares its bytes with the trusted base and the most recently accepted remote head. It leaves the submitted file intact. When disconnected, pull reports the last cached revision and exits with status 2. A first-ever offline visit needs a previously downloaded copy.
