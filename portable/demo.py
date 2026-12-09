"""Offline, end-to-end example. Run python3 -m portable.demo [new-directory]."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
from uuid import uuid4

from portable.archive import read_archive, write_archive
from portable.engine import Conflict, Ref, Store, Text, snapshot
from portable.report import write_report


BLOCK = "blk_01ARZ3NDEKTSV4RRFFQ69G5FAV"
FIRST = "The public demo is on Thursday."
SECOND = "The public demo is on Friday."
OFFLINE = "The public demo is on Monday."


def run(directory: Path) -> None:
    store = Store(directory / "blocks.sqlite")
    store.create_block(BLOCK, FIRST)
    for name, title, ref in [
        ("notes.md", "Meeting notes", Ref(BLOCK)),
        ("brief.md", "Project brief", Ref(BLOCK)),
        ("minutes.md", "Approved minutes", Ref(BLOCK, 1)),
    ]:
        store.create_document(name, [Text(f"# {title}\n\n"), ref, Text("\n")])

    # This file now belongs to an ordinary text editor, even without the store.
    base = store.open("brief.md")
    copy = directory / "offline-brief.md"
    copy.write_bytes(base.text.encode("utf-8"))
    copy.write_bytes(copy.read_bytes().replace(FIRST.encode(), OFFLINE.encode()))

    before = store.open("notes.md")
    change = before.text.replace(FIRST, SECOND).replace("Meeting notes", "Planning notes")
    request = uuid4().hex
    receipt = store.save(before.token, change, request)
    if store.save(before.token, change, request) != receipt:
        raise RuntimeError("Retry did not replay the same receipt")

    documents = {name: store.render(name, plain=True) for name in store.list_documents()}
    expected = {"brief.md": SECOND, "notes.md": SECOND, "minutes.md": FIRST}
    for name, phrase in expected.items():
        if phrase not in documents[name]:
            raise RuntimeError(f"{name} did not resolve the expected revision")
        print(f"{name:12} {phrase}")

    edited = copy.read_bytes().decode("utf-8")
    try:
        store.save(base.token, edited, uuid4().hex)
    except Conflict as exc:
        print(f"Offline proposal retained: {exc}")
    else:
        raise RuntimeError("An offline edit replaced a newer head")

    archive_path = directory / "review.zip"
    write_archive(archive_path, {"brief.md": edited}, bases={"brief.md": base.text},
                  history={"launch-date/v2.txt": store.read_block(BLOCK)[1]})
    review = read_archive(archive_path)
    if (review.dirty_paths != ("brief.md",) or review.documents["brief.md"] != edited
            or review.bases["brief.md"] != base.text or review.history["launch-date/v2.txt"] != SECOND):
        raise RuntimeError("Offline review archive lost a version")
    (directory / "brief-detached.md").write_bytes(documents["brief.md"].encode("utf-8"))
    write_report(directory / "review.html", block_id=BLOCK, documents=documents,
                 base=snapshot.decode(review.bases["brief.md"])[0].body,
                 current=review.history["launch-date/v2.txt"],
                 proposal=snapshot.decode(review.documents["brief.md"])[0].body)
    print("review.zip   Thursday base, Friday head, Monday proposal")
    print("review.html  Visual engineering log from this run")
    print("brief-detached.md contains readable prose with the current date.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", help="create a fresh directory to keep the files")
    args = parser.parse_args()
    if args.directory is None:
        with tempfile.TemporaryDirectory() as directory:
            run(Path(directory))
    else:
        args.directory.mkdir(exist_ok=False)
        run(args.directory)
        print(f"Files saved in {args.directory.resolve()}")


if __name__ == "__main__":
    main()
