"""Exercise author lookup against a real disposable Block Store."""

from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from .engine import Ref, Store
from .prewrite_lookup import lookup


A, B, C, D = ("blk_" + letter * 26 for letter in "ABCD")


class LookupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / "canonical.sqlite")
        self.store.create_block(A, "Collections end at noon.")
        self.store.create_block(B, "Collections end at noon.")
        self.store.create_block(C, "Guests must never enter unattended.")
        self.store.create_block(D, "Collections end at noon.")
        self.catalog = {
            A: {"owner": "Oak Logistics", "scope": "Oak depot"},
            B: {"owner": "Iris Logistics", "scope": "Oak depot"},
            D: {"owner": "Oak Logistics", "scope": "Oak airport"},
        }

    def test_paraphrase_keeps_distinct_ids_and_flags_owner_and_scope(self):
        result = lookup(self.store.path, "Pickup stops midday.", owner="Oak Logistics",
                        scope="Oak depot", source_catalog=self.catalog)
        candidates = {candidate["id"]: candidate for candidate in result["candidates"]}
        self.assertEqual(set(candidates), {A, B, D})
        self.assertTrue(all(item["match"] == "normalized_text" for item in candidates.values()))
        self.assertEqual(candidates[A]["risk"], ["verify_precise_fact"])
        self.assertIn("owner_mismatch", candidates[B]["risk"])
        self.assertIn("scope_mismatch", candidates[D]["risk"])
        self.assertEqual((candidates[A]["revision"], candidates[A]["body"]), (1, "Collections end at noon."))
        self.assertTrue(result["no_match_review"])
        self.assertTrue(result["creation_requires_confirmation"])

    def test_exact_match_still_reports_missing_authority(self):
        result = lookup(self.store.path, "Collections end at noon.", owner="Oak Logistics")
        self.assertEqual([item["id"] for item in result["candidates"]], [A, B, D])
        for item in result["candidates"]:
            self.assertEqual(item["match"], "exact_text")
            self.assertEqual(item["risk"], ["source_owner_unknown", "source_scope_unknown"])
            self.assertIsNone(item["source_owner"])
        self.assertTrue(result["no_match_review"])

        verified_metadata = lookup(self.store.path, "Collections end at noon.", owner="Oak Logistics",
                                   scope="Oak depot", source_catalog=self.catalog)
        self.assertFalse(verified_metadata["no_match_review"])
        self.assertTrue(verified_metadata["creation_requires_confirmation"])
        self.assertNotIn("selected", verified_metadata)

    def test_quote_and_opposite_policy_need_review(self):
        quote = lookup(self.store.path, "Historical quotation: “Collections end at noon.”",
                       owner="Oak Logistics", scope="Oak depot", source_catalog=self.catalog)
        self.assertTrue(quote["historical_quote"])
        self.assertTrue(quote["no_match_review"])
        self.assertTrue(all("historical_quote_review" in item["risk"] for item in quote["candidates"]))
        self.assertTrue(lookup(self.store.path, "> Collections end at noon.")["historical_quote"])

        opposite = lookup(self.store.path, "Guests may enter unattended.")
        candidate, = opposite["candidates"]
        self.assertEqual((candidate["id"], candidate["match"]), (C, "lexical"))
        self.assertIn("possible_polarity_mismatch", candidate["risk"])
        self.assertTrue(opposite["no_match_review"])

    def test_only_current_heads_and_readonly_no_match(self):
        self.store.create_document("source", [Ref(B)])
        view = self.store.open("source")
        self.store.save(view.token, view.text.replace("noon.", "13:00."), "publish-b-v2")
        before = self.store.path.read_bytes(), self.store.path.stat().st_mtime_ns
        result = lookup(self.store.path, "Pickup stops at 1 p.m.")
        candidate = next(item for item in result["candidates"] if item["id"] == B)
        self.assertEqual((candidate["match"], candidate["revision"], candidate["body"]),
                         ("normalized_text", 2, "Collections end at 13:00."))
        no_match = lookup(self.store.path, "Kites drift across a violet horizon.")
        self.assertEqual(no_match["candidates"], [])
        self.assertTrue(no_match["creation_requires_confirmation"])
        self.assertEqual((self.store.path.read_bytes(), self.store.path.stat().st_mtime_ns), before)
        missing = self.root / "missing.sqlite"
        with self.assertRaises(sqlite3.OperationalError):
            lookup(missing, "Some policy.")
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
