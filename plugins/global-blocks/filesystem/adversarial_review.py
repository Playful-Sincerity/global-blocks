"""Independent regression probes for snapshot semantics; no production store touched.

Run: python3 adversarial_review.py
These are engine-only assertions, not proof of ordinary filesystem interception.
"""
import unittest

from snapshot import Conflict, encode, plan_save, portal_syntax

BLOCK_ID = "blk_" + "A" * 26


class AdversarialReview(unittest.TestCase):
    def assert_live_reference_preserved_or_rejected(self, prefix, suffix):
        base = prefix + encode("body", BLOCK_ID, 1, "local") + suffix
        try:
            result = plan_save(base, base)
        except Conflict:
            # Unsupported adjacency may be rejected; never silently reinterpreted.
            return
        refs = list(portal_syntax.PORTAL_RE.finditer(result["document"]))
        self.assertEqual(len(refs), 1, "No-op contraction lost reference identity")
        self.assertIsNone(refs[0].group("pin"), "Local suffix silently pinned a live block")
        self.assertEqual(result["document"][:refs[0].start()], prefix)
        self.assertEqual(result["document"][refs[0].end():], suffix)

    def test_preceding_word_cannot_erase_reference(self):
        self.assert_live_reference_preserved_or_rejected("prefix", "")

    def test_following_word_cannot_erase_reference(self):
        self.assert_live_reference_preserved_or_rejected("", "suffix")

    def test_local_version_suffix_cannot_pin_reference(self):
        self.assert_live_reference_preserved_or_rejected("", "@v7")

    def test_live_and_pinned_duplicate_can_coexist(self):
        live = encode("body", BLOCK_ID, 1, "local")
        historical = encode("body", BLOCK_ID, 1, "local", "pinned")
        base = live + "\n" + historical
        edited = base.replace("\nbody\n", "\nchanged\n", 1)
        result = plan_save(base, edited)
        self.assertEqual(len(result["updates"]), 1)
        self.assertEqual(result["updates"][0]["content"], "changed")
        self.assertEqual(result["document"], BLOCK_ID + "\n" + BLOCK_ID + "@v1")


if __name__ == "__main__":
    unittest.main()
