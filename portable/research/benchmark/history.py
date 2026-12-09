"""Compare the stored histories of identical source edits in local Git and Global Blocks."""
from contextlib import closing
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from portable.engine import Ref, Store, Text

ID = "blk_" + "8" * 26
FILES = 96
REVISIONS = 64


def body(revision):
    return f"Dispatch authorization {revision:03d} applies at the Alder depot.\n"


def layout(i):
    mode = ("live",) * 6 + ("pinned", "local")
    return f"guide-{i:03d}.md", f"# Depot guide {i:03d}\n\n", mode[i % 8]


def gold(i, revision):
    name, prefix, mode = layout(i)
    return (prefix + body(revision if mode == "live" else 1)).encode()


def git(directory, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="Benchmark", GIT_AUTHOR_EMAIL="fixture@example.invalid",
               GIT_COMMITTER_NAME="Benchmark", GIT_COMMITTER_EMAIL="fixture@example.invalid")
    return subprocess.check_output(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args], cwd=directory, env=env)


def bytes_used(directory):
    paths = [p for p in directory.rglob("*") if p.is_file()]
    return {"working": sum(p.stat().st_size for p in paths if ".git" not in p.parts),
            "git_metadata_including_objects": sum(p.stat().st_size for p in paths if ".git" in p.parts)}


def measure(method, root):
    directory = root / method
    directory.mkdir()
    block = method == "blocks"
    materialized = method == "git-files"
    manifest = []
    if block:
        store = Store(directory / "blocks.sqlite")
        store.create_block(ID, body(1))
        store.create_document("source", [Ref(ID)])
    else:
        git(directory, "init", "-q")
        (directory / "source.txt").write_text(body(1))
    for i in range(FILES):
        name, prefix, mode = layout(i)
        if block:
            part = Text(body(1)) if mode == "local" else Ref(ID, 1 if mode == "pinned" else None)
            store.create_document(name, [Text(prefix), part])
        elif materialized:
            (directory / name).write_bytes(gold(i, 1))
        else:
            # Keep independent text in the layout. Pinned text reads the immutable v1 snapshot.
            manifest.append([name, prefix, mode, body(1) if mode == "local" else None])
    if not block:
        if not materialized:
            (directory / "layout.json").write_text(json.dumps(manifest))
            (directory / "pinned-v1.txt").write_text(body(1))
        git(directory, "add", ".")
        git(directory, "commit", "-qm", "Initial corpus")

    def read_batch(indices):
        if block:
            return [store.render(layout(i)[0], plain=True).encode() for i in indices]
        if materialized:
            return [(directory / layout(i)[0]).read_bytes() for i in indices]
        rows = json.loads((directory / "layout.json").read_text())
        live = (directory / "source.txt").read_text()
        pinned = (directory / "pinned-v1.txt").read_text()
        result = []
        for i in indices:
            _, prefix, mode, local = rows[i]
            chosen = {"live": live, "pinned": pinned, "local": local}[mode]
            result.append((prefix + chosen).encode())
        return result

    publications = []
    for rev in range(2, REVISIONS + 1):
        start = perf_counter_ns()
        if block:
            view = store.open("source")
            saved = store.save(view.token, view.text.replace(body(rev-1), body(rev)), f"rev-{rev}")
            assert saved.updated_block == (ID, rev)
        else:
            (directory / "source.txt").write_text(body(rev))
            if materialized:
                for i in range(FILES):
                    if layout(i)[2] == "live":
                        (directory / layout(i)[0]).write_bytes(gold(i, rev))
            git(directory, "commit", "-qam", f"Source revision {rev}")
        publications.append(perf_counter_ns() - start)
        offset = (rev % (FILES // 8)) * 8
        cohort = [offset+rev % 6, offset+6, offset+7]
        assert read_batch(cohort) == [gold(i, rev) for i in cohort]

    start = perf_counter_ns()
    final = read_batch(range(FILES))
    render_ns = perf_counter_ns() - start
    assert final == [gold(i, REVISIONS) for i in range(FILES)]
    before = bytes_used(directory)
    objects_before = None if block else git(directory, "count-objects", "-v").decode()
    start = perf_counter_ns()
    if block:
        with closing(sqlite3.connect(store.path)) as db:
            db.execute("VACUUM")
    else:
        git(directory, "gc", "--no-detach", "--quiet")
    compact_ns = perf_counter_ns() - start
    after = bytes_used(directory)
    objects_after = None if block else git(directory, "count-objects", "-v").decode()
    if block:
        timeline = [store.read_block(ID, rev)[1] for rev in range(1,REVISIONS+1)]
    else:
        commits = git(directory, "rev-list", "--reverse", "HEAD").decode().splitlines()
        timeline = [git(directory, "show", sha + ":source.txt").decode() for sha in commits]
    assert timeline == [body(rev) for rev in range(1,REVISIONS+1)]
    return dict(method=method, publish_ns=publications, total_publish_ns=sum(publications),
                final_render_ns=render_ns, compact_ns=compact_ns, before_bytes=before,
                after_bytes=after, objects_before=objects_before, objects_after=objects_after,
                verified_final_files=len(final), verified_revisions=len(timeline))


def main():
    with TemporaryDirectory(prefix="gb-history-") as tmp:
        rows = [measure(arm, Path(tmp)) for arm in ["git-files", "git-layout", "blocks"]]
    print(json.dumps(dict(system=platform.system(), arch=platform.machine(), python=platform.python_version(),
                          git=subprocess.check_output(["git", "--version"],text=True).strip(),
                          sqlite=sqlite3.sqlite_version, files=FILES, revisions=REVISIONS, rows=rows), indent=2))


if __name__ == "__main__":
    main()
