"""Check out connected text to a directory and explicitly publish edits."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys

from portable.engine import Conflict, Store


PROPOSAL = "document.md"
BASE = "base.md"
RECEIPT = "checkout.json"
FORMAT = 1


def _existing_store(path: Path) -> Path:
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Expected a SQLite store file at {path}")
    return path


def _checkout(store_path: Path, document_id: str, directory: Path) -> None:
    directory.mkdir()
    view = Store(store_path).open(document_id)
    data = view.text.encode("utf-8")
    receipt = {
        "format": FORMAT,
        "store": str(store_path),
        "document_id": document_id,
        "token": view.token,
        "base_sha256": sha256(data).hexdigest(),
    }
    for filename in (BASE, PROPOSAL):
        with (directory / filename).open("xb") as output:
            output.write(data)
    pending = directory / (RECEIPT + ".tmp")
    with pending.open("x", encoding="utf-8") as output:
        json.dump(receipt, output, sort_keys=True, indent=2)
        output.write("\n")
    pending.replace(directory / RECEIPT)


def _receipt(directory: Path, store_path: Path) -> dict:
    with (directory / RECEIPT).open(encoding="utf-8") as source:
        receipt = json.load(source)
    if (
        not isinstance(receipt, dict)
        or type(receipt.get("format")) is not int
        or receipt["format"] != FORMAT
        or any(not isinstance(receipt.get(key), str) or not receipt[key]
               for key in ("document_id", "token", "store", "base_sha256"))
    ):
        raise ValueError("Invalid checkout receipt")
    if receipt["store"] != str(store_path):
        raise ValueError("Checkout belongs to a different store path")
    return receipt


def _publish(store_path: Path, directory: Path, receipt: dict) -> None:
    data = (directory / PROPOSAL).read_bytes()
    edited = data.decode("utf-8")
    token = receipt["token"]
    key = f"offline-copy:{token}:{sha256(data).hexdigest()}"
    result = Store(store_path).save(token, edited, key)
    print(json.dumps(asdict(result), sort_keys=True))


def _inspect(store_path: Path, directory: Path, receipt: dict, version: str) -> None:
    if version == "base":
        data = (directory / BASE).read_bytes()
        if sha256(data).hexdigest() != receipt["base_sha256"]:
            raise ValueError("Local base bytes differ from the checkout receipt")
    elif version == "proposal":
        data = (directory / PROPOSAL).read_bytes()
    else:
        data = Store(store_path).render(receipt["document_id"]).encode("utf-8")
    sys.stdout.buffer.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    checkout = commands.add_parser("checkout", help="create a new edit directory")
    publish = commands.add_parser("publish", help="conditionally save document.md")
    inspect = commands.add_parser("inspect", help="write exact bytes for review")
    for command in (checkout, publish, inspect):
        command.add_argument("store", type=Path)
        if command is checkout:
            command.add_argument("document")
        command.add_argument("directory", type=Path)
    inspect.add_argument("version", choices=("base", "proposal", "current"))
    args = parser.parse_args(argv)
    try:
        store_path = _existing_store(args.store)
        if args.command == "checkout":
            _checkout(store_path, args.document, args.directory)
            return 0
        receipt = _receipt(args.directory, store_path)
        if args.command == "publish":
            _publish(store_path, args.directory, receipt)
        else:
            _inspect(store_path, args.directory, receipt, args.version)
    except Conflict as exc:
        print(f"Publish conflict: {exc}", file=sys.stderr)
        print("Review with inspect base, inspect proposal, and inspect current. "
              "Use a fresh checkout directory to reapply the intended edit.", file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        print(f"Copy command failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
