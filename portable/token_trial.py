"""Count fixed rendered inputs with: uv run --with tiktoken==0.12.0 python -B -m portable.token_trial"""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

import tiktoken

from portable.engine import Ref, Store, Text
from portable.measure import BLOCK_ID, NEW, OLD, SCALES


ENCODING = "o200k_base"
FIXTURE = "cafe-status-edit/v1"
CORRECTION = json.dumps({
    "scope": "Every live occurrence of the block in these already-known documents",
    "block": BLOCK_ID,
    "from_revision": 1,
    "to_revision": 2,
    "replace_suffix": ["Status: draft.", "Status: ready."],
}, ensure_ascii=False, separators=(",", ":"))


def summarize(encoding, inputs: list[str], *, details: bool) -> dict:
    rows = []
    combined = sha256()
    for text in inputs:
        data = text.encode("utf-8")
        combined.update(len(data).to_bytes(8, "big"))
        combined.update(data)
        rows.append({
            "utf8_bytes": len(data),
            "tokens": len(encoding.encode_ordinary(text)),
            "sha256": sha256(data).hexdigest(),
        })
    totals = {
        "inputs": len(rows),
        "utf8_bytes": sum(row["utf8_bytes"] for row in rows),
        "tokens": sum(row["tokens"] for row in rows),
        "framed_sha256": combined.hexdigest(),
    }
    if details:
        totals["per_input"] = rows
    return totals


def measure(path: Path, count: int, encoding, *, details: bool) -> dict:
    store = Store(path)
    store.create_block(BLOCK_ID, OLD)
    documents = [f"cafe-notes-{index:03}.md" for index in range(count)]

    # Fixture-only occurrence seeds make envelope bytes replayable.
    ids = [uuid5(NAMESPACE_URL, f"{FIXTURE}/{document}") for document in documents]
    with patch("portable.engine.uuid4", side_effect=ids):
        for index, document in enumerate(documents):
            store.create_document(document, (
                Text(f"# Café notes, shift {index:03}\n\n"),
                Ref(BLOCK_ID),
                Text(f"\n\nLocal handoff for shift {index:03}.\n"),
            ))

    old_plain = [store.render(doc, plain=True) for doc in documents]
    old_connected = [store.render(doc) for doc in documents]
    view = store.open(documents[0])
    save = store.save(view.token, view.text.replace(OLD, NEW, 1), "status-edit")
    patch_data = json.loads(CORRECTION)
    if save.updated_block != (patch_data["block"], patch_data["to_revision"]):
        raise RuntimeError(f"Unexpected block save receipt: {save}")
    if not store.read_block(BLOCK_ID, patch_data["from_revision"])[1].endswith(
        patch_data["replace_suffix"][0]
    ):
        raise RuntimeError("Correction does not apply to the known shared revision")

    new_plain = [store.render(doc, plain=True) for doc in documents]
    new_connected = [store.render(doc) for doc in documents]
    before, after = patch_data["replace_suffix"]
    if any(text.count(before) != 1 for text in old_plain):
        raise RuntimeError("Correction must identify a unique suffix in each plain document")
    if [text.replace(before, after, 1) for text in old_plain] != new_plain:
        raise RuntimeError("Correction does not reproduce the updated plain fixture bytes")

    arms = {
        "initial_plain_documents": old_plain,
        "initial_connected_documents": old_connected,
        "full_plain_reread": new_plain,
        "full_connected_reread": new_connected,
        "incremental_correction": [CORRECTION],
        "known_plain_plus_correction": old_plain + [CORRECTION],
        "known_connected_plus_correction": old_connected + [CORRECTION],
    }
    return {
        "documents": count,
        **{label: summarize(encoding, inputs, details=details) for label, inputs in arms.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true", help="include per-input counts and digests")
    args = parser.parse_args()
    encoding = tiktoken.get_encoding(ENCODING)
    with TemporaryDirectory(prefix="gb-token-trial-") as directory:
        results = [
            measure(Path(directory) / f"store-{count}.sqlite", count, encoding, details=args.details)
            for count in SCALES
        ]
    print(json.dumps({
        "encoding": encoding.name,
        "tiktoken_version": version("tiktoken"),
        "fixture": FIXTURE,
        "correction_input": CORRECTION,
        "accounting": (
            "Separately encode each exact text payload; sum UTF-8 bytes and token lengths. "
            "Digest each arm over ordered input payloads, each prefixed by its 8-byte big-endian length."
        ),
        "scope": (
            "A reader with all initial documents and the mapping of live occurrences can apply a "
            "single status correction. The trial verifies reconstructed plain fixture bytes, "
            "not reconstructed current connected envelopes or model comprehension."
        ),
        "limits": (
            "First-read costs are shown separately. Known-plus-correction includes the measured "
            "payloads retained under that strategy; actual context retention, message wrappers, "
            "prompt-cache accounting, API billing, and model behavior are outside this trial."
        ),
        "results": results,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
