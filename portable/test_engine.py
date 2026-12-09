"""Integration tests against real SQLite files and subprocess recovery."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest

from portable.engine import Conflict, Ref, SaveResult, Store, Text, snapshot


FIRST = "blk_" + "0" * 26
SECOND = "blk_" + "1" * 26


class StoreTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "blocks.db"
        self.store = Store(self.path)
        self.store.create_block(FIRST, "Shared body 🧭\n")
        self.store.create_block(SECOND, "Another body")
        self.store.create_document("a.md", (Text("Intro\n"), Ref(FIRST), Text("\nEnd\n")))
        self.store.create_document("b.md", (Ref(FIRST),))
        self.store.create_document("pinned.md", (Ref(FIRST, 1),))

    def save_both(self, request_id="save-a"):
        base = self.store.open("a.md")
        return self.store.save(
            base.token, base.text.replace("Intro", "Opening").replace("Shared body", "Changed body"),
            request_id,
        )

    def test_prose_and_block_commit_then_live_and_pinned_reads_diverge(self):
        self.assertEqual(self.save_both(), SaveResult("a.md", 2, (FIRST, 2)))
        other = Store(self.path)
        self.assertEqual(other.render("a.md", plain=True), "Opening\nChanged body 🧭\n\nEnd\n")
        self.assertEqual(other.render("b.md", plain=True), "Changed body 🧭\n")
        self.assertEqual(other.render("pinned.md", plain=True), "Shared body 🧭\n")
        self.assertEqual(other.read_block(FIRST, 1), (1, "Shared body 🧭\n"))
        self.assertEqual(other.list_documents(), ["a.md", "b.md", "pinned.md"])

    def test_connected_render_is_repeatable_and_keeps_occurrences_across_prose_edits(self):
        self.store.create_document("repeat.md", (Ref(FIRST), Text("\nBetween\n"), Ref(FIRST)))
        initial = self.store.render("repeat.md")
        first = self.store.open("repeat.md")
        second = self.store.open("repeat.md")
        self.assertEqual(first.text, initial)
        self.assertEqual(second.text, initial)
        self.assertNotEqual(first.token, second.token)
        tokens = [block.metadata["token"] for block in snapshot.decode(initial)]
        self.assertEqual(len(set(tokens)), 2)
        edit = first.text.replace("Between", "Separating prose")
        self.store.save(first.token, edit, "repeat-edit")
        self.assertEqual(Store(self.path).render("repeat.md"), edit)

    def test_literal_occurrence_closer_in_later_body_keeps_render_readable_and_stable(self):
        target = self.store.open("b.md")
        token = snapshot.decode(target.text)[0].metadata["token"]
        closer = "\n" + snapshot.END + token + " -->"
        source = self.store.open("a.md")
        edit = source.text.replace("Shared body", "Shared body" + closer)
        self.store.save(source.token, edit, "introduce-literal-closer")
        rendered = self.store.render("b.md")
        self.assertEqual(rendered, self.store.open("b.md").text)
        block, = snapshot.decode(rendered)
        self.assertIn(closer, block.body)
        self.assertNotEqual(block.metadata["token"], token)
        fresh = self.store.open("b.md")
        self.store.save(fresh.token, "Prose\n" + fresh.text, "collision-prose-edit")
        self.assertEqual(self.store.render("b.md"), "Prose\n" + rendered)

    def test_render_does_not_persist_a_base(self):
        self.store.render("a.md")
        self.store.render("a.md", plain=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM edit_bases").fetchone(), (0,))

    def test_literal_block_id_stays_prose_and_cannot_attach_a_forged_envelope(self):
        self.store.create_document("literal.md", [Text("Mention " + FIRST)])
        view = self.store.open("literal.md")
        self.assertEqual(snapshot.decode(view.text), [])
        forged = snapshot.encode("Shared body 🧭\n", FIRST, 1, "literal.md")
        with self.assertRaises(Conflict):
            self.store.save(view.token, view.text + "\n" + forged, "forge-with-save")
        with self.assertRaises(Conflict):
            self.store.create_document("forged.md", [Text(forged)])

    def test_two_modified_blocks_and_pinned_edit_fail_without_writes(self):
        self.store.create_document("two.md", (Ref(FIRST), Text("\n"), Ref(SECOND)))
        view = self.store.open("two.md")
        with self.assertRaises(Conflict):
            self.store.save(view.token, view.text.replace("body", "edit"), "two")
        pinned = self.store.open("pinned.md")
        with self.assertRaises(Conflict):
            self.store.save(pinned.token, pinned.text.replace("body", "edit"), "pinned")
        self.assertEqual(self.store.read_block(FIRST), (1, "Shared body 🧭\n"))
        self.assertEqual(self.store.read_block(SECOND), (1, "Another body"))

    def test_duplicate_occurrences_require_agreement(self):
        self.store.create_document("duplicate.md", (Ref(FIRST), Text("\n"), Ref(FIRST)))
        view = self.store.open("duplicate.md")
        with self.assertRaises(Conflict):
            self.store.save(view.token, view.text.replace("body", "edit", 1), "disagree")
        result = self.store.save(view.token, view.text.replace("body", "edit"), "agree")
        self.assertEqual(result.updated_block, (FIRST, 2))
        self.assertEqual(self.store.render("duplicate.md", plain=True), "Shared edit 🧭\n\nShared edit 🧭\n")

    def test_removing_complete_envelope_does_not_remove_block(self):
        view = self.store.open("a.md")
        occurrence, = snapshot.decode(view.text)
        edited = view.text[:occurrence.start] + view.text[occurrence.end:]
        result = self.store.save(view.token, edited, "remove-ref")
        self.assertEqual(result, SaveResult("a.md", 2, None))
        self.assertEqual(self.store.render("a.md", plain=True), "Intro\n\nEnd\n")
        self.assertEqual(self.store.render("b.md", plain=True), "Shared body 🧭\n")

    def test_metadata_and_unknown_base_conflicts(self):
        view = self.store.open("a.md")
        forged = view.text.replace('"mode": "live"', '"mode": "pinned"')
        self.assertNotEqual(forged, view.text)
        with self.assertRaises(Conflict):
            self.store.save(view.token, forged, "tampered")
        with self.assertRaises(Conflict):
            self.store.save("unknown token", view.text, "unknown")
        self.assertEqual(self.store.open("a.md").revision, 1)

    def test_stale_document_conflicts_and_unchanged_live_block_does_not(self):
        view = self.store.open("a.md")
        stale_other = self.store.open("b.md")
        self.save_both()
        with self.assertRaisesRegex(Conflict, "Document changed"):
            self.store.save(view.token, view.text.replace("Intro", "Discarded"), "stale-doc")
        with self.assertRaisesRegex(Conflict, "Shared block changed"):
            self.store.save(stale_other.token, stale_other.text.replace("body", "stale"), "stale-block")
        self.assertEqual(self.store.save(stale_other.token, "Preface\n" + stale_other.text, "only-prose"),
                         SaveResult("b.md", 2, None))
        self.assertEqual(self.store.render("b.md", plain=True), "Preface\nChanged body 🧭\n")

    def test_retry_recovers_original_receipt_after_other_writes(self):
        base = self.store.open("a.md")
        edit = base.text.replace("Intro", "Opening").replace("Shared", "First")
        first = self.store.save(base.token, edit, "stable-key")
        new_base = self.store.open("a.md")
        self.store.save(new_base.token, new_base.text.replace("First", "Second"), "newer")
        reopened = Store(self.path)
        self.assertEqual(reopened.save(base.token, edit, "stable-key"), first)
        with self.assertRaises(Conflict):
            reopened.save(base.token, edit + "\n", "stable-key")
        with self.assertRaises(Conflict):
            reopened.save(new_base.token, edit, "stable-key")
        self.assertEqual(reopened.read_block(FIRST), (3, "Second body 🧭\n"))

    def test_two_clients_racing_on_shared_head_have_one_winner(self):
        barrier = Barrier(2)
        first = self.store.open("a.md")
        second = self.store.open("b.md")

        def save(view, label):
            other = Store(self.path)
            barrier.wait()
            try:
                return other.save(view.token, view.text.replace("Shared", label), label)
            except Conflict as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(save, first, "alpha")
            b = pool.submit(save, second, "beta")
            outcomes = [a.result(), b.result()]
        self.assertEqual(sum(isinstance(result, SaveResult) for result in outcomes), 1)
        self.assertTrue(any(isinstance(result, str) and "Shared block changed" in result
                            for result in outcomes))
        self.assertEqual(self.store.read_block(FIRST)[0], 2)

    def test_subprocess_death_after_both_writes_recovers_old_state_and_retries(self):
        view = self.store.open("a.md")
        edit = view.text.replace("Intro", "Opening").replace("Shared", "Changed")
        child = subprocess.run(
            [
                sys.executable, "-c",
                """
import os
import sys
from portable.engine import Store

class CrashAtReceipt(Store):
    def _connect(self):
        db = super()._connect()
        def die():
            os._exit(73)
        db.create_function("die", 0, die)
        db.execute("CREATE TEMP TRIGGER crash BEFORE INSERT ON saves BEGIN SELECT die(); END")
        return db

CrashAtReceipt(sys.argv[1]).save(sys.argv[2], sys.argv[3], "crash")
""",
                str(self.path), view.token, edit,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(child.returncode, 73, child.stderr)
        reopened = Store(self.path)
        self.assertEqual(reopened.render("a.md", plain=True), "Intro\nShared body 🧭\n\nEnd\n")
        self.assertEqual(reopened.read_block(FIRST), (1, "Shared body 🧭\n"))
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM saves").fetchone(), (0,))
        receipt = reopened.save(view.token, edit, "crash")
        self.assertEqual(receipt, SaveResult("a.md", 2, (FIRST, 2)))


if __name__ == "__main__":
    unittest.main()
