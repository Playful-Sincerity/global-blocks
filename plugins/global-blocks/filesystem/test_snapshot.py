"""Pure save-contract tests. No store, hooks, daemon, or filesystem interception."""
import unittest

from snapshot import Conflict, decode, digest, encode, plain_export, plan_save

ID = "blk_" + "A" * 26


def change_body(document, body, occurrence=0):
    block = decode(document)[occurrence]
    header_end = document.index(" -->\n", block.start) + len(" -->\n")
    return document[:header_end] + body + document[header_end + len(block.body):]


class SnapshotTests(unittest.TestCase):
    def test_lossless_bodies(self):
        for body in ("", "\n", " a \n\n", "é 10n²+2 👩‍💻\r\n", "x" * 20000,
                     "| a | b |\n| c | d |", "<!-- gb-snapshot:1 fake -->\ntext\n<!-- /gb-snapshot:other -->"):
            with self.subTest(body=body[:40]):
                encoded = encode(body, ID, 1, "source --> weird")
                self.assertEqual(decode(encoded)[0].body, body)
                self.assertEqual(plain_export("Before\n" + encoded + "\nAfter"), "Before\n" + body + "\nAfter")
                self.assertEqual(plan_save(encoded, encoded), {"document": ID, "updates": []})

    def test_surrounding_edit(self):
        base = "before " + encode("body", ID, 1, "source") + " after"
        result = plan_save(base, base.replace("before", "new before"))
        self.assertEqual(result, {"document": "new before " + ID + " after", "updates": []})

    def test_update_and_prose(self):
        base = "before " + encode("body", ID, 3, "source")
        result = plan_save(base, change_body(base, "new\n").replace("before", "changed"))
        self.assertEqual(result["document"], "changed " + ID)
        self.assertEqual(result["updates"], [{"block_id": ID, "content": "new\n",
                                             "expected_version": 3, "expected_hash": digest("body")}])

    def test_duplicate_disagreement(self):
        base = encode("body", ID, 1, "source") + "\n" + encode("body", ID, 1, "source")
        with self.assertRaisesRegex(Conflict, "disagree"):
            plan_save(base, change_body(base, "changed"))
        changed = change_body(change_body(base, "changed"), "changed", 1)
        self.assertEqual(len(plan_save(base, changed)["updates"]), 1)

    def test_metadata_modified(self):
        base = encode("body", ID, 1, "source")
        with self.assertRaisesRegex(Conflict, "immutable"):
            plan_save(base, base.replace('"version": 1', '"version": 2'))

    def test_pinned(self):
        base = encode("body", ID, 1, "source", "pinned")
        self.assertEqual(plan_save(base, base)["document"], ID + "@v1")
        with self.assertRaisesRegex(Conflict, "Pinned"):
            plan_save(base, change_body(base, "changed"))

    def test_complete_deletion(self):
        envelope = encode("body", ID, 1, "source")
        base = "prefix\n" + envelope + "\nsuffix"
        self.assertEqual(plan_save(base, "prefix\n\nsuffix"),
                         {"document": "prefix\n\nsuffix", "updates": []})

    def test_stripped_metadata_rejected(self):
        base = encode("body", ID, 1, "source")
        with self.assertRaises(Conflict):
            plan_save(base, "body")
        with self.assertRaises(Conflict):
            plan_save(base, "rewritten body")

    def test_broken_markers(self):
        base = encode("body", ID, 1, "source")
        for edited in (base.replace("<!-- /gb-snapshot:", "<!-- /broken:"),
                       base.replace("<!-- gb-snapshot:", "<!-- broken:"),
                       base.replace('"origin"', '"unknown"'), base + base):
            with self.subTest(edited=edited[:40]), self.assertRaises(Conflict):
                plan_save(base, edited)

    def test_bad_base_hash(self):
        base = encode("body", ID, 1, "source")
        bad = change_body(base, "corrupt")
        with self.assertRaisesRegex(Conflict, "Base snapshot"):
            plan_save(bad, bad)

    def test_identity_validation(self):
        for block_id in ("../bad", "blk_" + "A" * 25, "blk_" + "I" * 26):
            with self.assertRaises(Conflict):
                encode("body", block_id, 1, "source")

    def test_ambiguous_reference_adjacency(self):
        block = encode("body", ID, 1, "source")
        for base in ("prefix" + block, block + "suffix", block + "@v7"):
            with self.subTest(base=base[:40]), self.assertRaisesRegex(Conflict, "adjacency"):
                plan_save(base, base)

    def test_nested_export_refused(self):
        nested = encode(encode("inner", ID, 1, "source"), ID, 2, "source")
        with self.assertRaisesRegex(Conflict, "Nested"):
            plain_export(nested)


if __name__ == "__main__":
    unittest.main()
