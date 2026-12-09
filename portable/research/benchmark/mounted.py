"""Time real mounted reads against indexed materialization on ordinary Linux files."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import platform
from random import Random
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from portable.engine import Ref, Store, Text
from portable.linux.smoke import mounted

SOURCE = "blk_" + "7" * 26


def body(revision):
    return f"The depot closes at slot {revision:05d}.\n"


def prefix(name):
    return f"# Operations record {name}\n\n"


def kind(index):
    return "live" if index % 8 < 6 else ("pin" if index % 8 == 6 else "local")


def replace_file(path, data):
    temporary = path.with_suffix(".next")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def run_size(root, size, rounds, reader):
    plain = root / "ordinary"
    mount = root / "mounted"
    plain.mkdir()
    mount.mkdir()
    source_file = root / "source.txt"
    source_file.write_text(body(1))
    store = Store(root / "blocks.sqlite")
    store.create_block(SOURCE, body(1))
    store.create_document("authority.md", [Ref(SOURCE)])
    names = [f"guide-{i:04d}.md" for i in range(size)]
    live = []
    for i, name in enumerate(names):
        mode = kind(i)
        if mode == "live":
            live.append(name)
        part = Text(body(1)) if mode == "local" else Ref(SOURCE, 1 if mode == "pin" else None)
        store.create_document(name, [Text(prefix(name)), part])
        (plain / name).write_bytes((prefix(name) + body(1)).encode())

    def publish(arm, revision):
        if arm == "ordinary":
            replace_file(source_file, body(revision).encode())
            for name in live:
                replace_file(plain / name, (prefix(name) + body(revision)).encode())
        else:
            view = store.open("authority.md")
            saved = store.save(view.token, view.text.replace(body(revision-1), body(revision)),
                               f"update-{revision}")
            assert saved.updated_block == (SOURCE, revision)

    results = []
    module = "portable.research.benchmark.reused_reader" if reader == "reused" else "portable.linux.mount"
    with mounted(store.path, mount, shutil.which("fusermount"), module=module):
        revision = 1
        for reads in [1, 16, size]:
            for pair in range(rounds):
                revision += 1
                indices = [0] if reads == 1 else list(range(size))
                if reads == 16:
                    indices = Random(size * 17 + pair).sample(range(size), 16)
                expected = [(prefix(names[i]) + body(revision if kind(i) == "live" else 1)).encode()
                            for i in indices]
                arms = ["ordinary","blocks"]
                if revision % 2:
                    arms.reverse()
                for arm in arms:
                    folder = plain if arm == "ordinary" else mount
                    paths = [folder / names[i] for i in indices]
                    t0 = perf_counter_ns()
                    publish(arm, revision)
                    t1 = perf_counter_ns()
                    actual = [p.read_bytes() for p in paths]
                    t2 = perf_counter_ns()
                    if actual != expected:
                        raise AssertionError((size, reads, pair, arm, "projection differs"))
                    results.append(dict(arm=arm, files=size, opened=reads, pair=pair,
                                        revision=revision, order=arms.index(arm), verified=len(actual),
                                        modes=dict(Counter(kind(i) for i in indices)),
                                        publish_ns=t1-t0, open_read_ns=t2-t1))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[32,256,1024])
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--reader", choices=("original", "reused"), default="original")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1 or any(n <= 16 or n % 8 for n in args.sizes):
        parser.error("Use normal Python, positive rounds, and multiples of eight greater than 16")
    rows = []
    for size in args.sizes:
        with TemporaryDirectory(prefix="gb-mounted-bench-") as directory:
            rows.extend(run_size(Path(directory),size,args.rounds,args.reader))
    print(json.dumps(dict(system=platform.uname()._replace(node="container")._asdict(),
                          python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                          rounds=args.rounds, reader=args.reader, rows=rows), indent=2))


if __name__ == "__main__":
    main()
