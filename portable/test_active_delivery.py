import json
from pathlib import Path
from tempfile import TemporaryDirectory
import shlex
import subprocess
import sys
import unittest

from portable.active_codex import _ack_line, ack_command, handle, hook_settings, read_command
from portable.active_delivery import BATCH_SIZE, MAX_BODY_BYTES, ActiveDelivery, read_frame
from portable.engine import Ref, Store, Text, snapshot


BLOCK = "blk_" + "A" * 26
OTHER = "blk_" + "B" * 26
OLD = "The synthetic lantern code is amber-otter."
NEW = "The synthetic lantern code is indigo-fern."


def publish(store, document, new, request_id):
    view = store.open(document)
    occurrence = next(block for block in snapshot.decode(view.text) if block.metadata["mode"] == "live")
    head_end = view.text.index(" -->\n", occurrence.start) + len(" -->\n")
    changed = view.text[:head_end] + new + view.text[head_end + len(occurrence.body):]
    return store.save(view.token, changed, request_id)


class ActiveDeliveryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "fixture.sqlite"
        self.store = Store(self.path)
        self.store.create_block(BLOCK, OLD)
        self.store.create_block(OTHER, "Other source")
        self.store.create_document("live.md", [Text("Fixture\n"), Ref(BLOCK), Text("\n")])
        self.store.create_document("publisher.md", [Ref(BLOCK)])
        self.store.create_document("archive.md", [Ref(BLOCK, 1), Text("\n"), Ref(OTHER)])
        self.v1 = read_frame(self.store, "live.md")
        self.delivery = ActiveDelivery(self.store)

    def tool_event(self, response, *, command=None, session="reader"):
        return {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash",
                "tool_input": {"command": command or read_command(self.path, "live.md")},
                "tool_response": response}

    def test_optional_cursor_reaches_other_pending_sources_without_acknowledging(self):
        ids = [f"blk_{i:026X}" for i in range(6)]
        for ident in ids:
            self.store.create_block(ident, "original")
            self.store.create_document(ident, [Ref(ident)])
            self.delivery.observe("paging", read_frame(self.store, ident))
            view = self.store.open(ident)
            self.store.save(view.token, view.text.replace("original", "new"), "advance-"+ident)
        first = self.delivery.pending("paging")
        self.assertEqual([c.block_id for c in first], ids[:4])
        second = self.delivery.pending("paging", after_block=first[-1].block_id)
        self.assertEqual([c.block_id for c in second], ids[4:] + ids[:2])
        self.assertEqual(self.delivery.pending("paging"), first)
        self.assertEqual([c.token for c in second[2:]], [c.token for c in first[:2]])

    def test_quiet_hook_subprocess_can_run_while_a_publisher_holds_the_writer_lock(self):
        self.delivery.observe("reader", self.v1)
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "reader"}
        with self.store._transaction():
            result = subprocess.run(
                [sys.executable, "-B", "-m", "portable.active_codex", "hook", str(self.path)],
                input=json.dumps(event), capture_output=True, text=True, timeout=4, check=True,
            )
        self.assertEqual((result.stdout.strip(), result.stderr.strip()), ("", ""))

    def test_partial_pinned_and_replayed_reads(self):
        for partial in [self.v1[:200], self.v1[80:], self.v1[:200] + self.v1[300:],
                        self.v1.replace(OLD, NEW)]:
            self.assertIsNone(handle(self.delivery, self.tool_event(partial, session="partial")))
        self.assertEqual(self.delivery.observe("pinned", read_frame(self.store, "archive.md")), 1)
        self.assertIsNone(handle(self.delivery, self.tool_event(self.v1)))
        publish(self.store, "publisher.md", NEW, "rev2")
        self.assertEqual(self.delivery.pending("partial"), [])
        self.assertEqual(self.delivery.pending("pinned"), [])
        self.assertEqual(self.delivery.pending("reader")[0].revision, 2)
        self.assertEqual(self.delivery.observe("reader", read_frame(self.store, "live.md")), 1)
        self.assertEqual(self.delivery.observe("reader", self.v1), 0)
        self.assertEqual(self.delivery.pending("reader"), [])

    def test_hooks_retry_after_resume_and_ack_is_session_scoped(self):
        self.delivery.observe("reader", self.v1)
        self.delivery.observe("peer", self.v1)
        publish(self.store, "publisher.md", NEW, "rev2")
        wake = {"hook_event_name": "UserPromptSubmit", "session_id": "reader"}
        response = handle(self.delivery, wake)
        correction, = self.delivery.pending("reader")
        self.assertIn(NEW, json.dumps(response))
        resumed = ActiveDelivery(Store(self.path))
        self.assertEqual(handle(resumed, wake), response)
        self.assertEqual(resumed.acknowledge("peer", [correction.token]), 0)
        command = ack_command([correction.token])
        self.assertIsNotNone(handle(resumed, self.tool_event("", command=command)))
        self.assertIsNone(handle(resumed, self.tool_event(_ack_line([correction.token]), command=command)))
        self.assertEqual(resumed.acknowledge("reader", [correction.token]), 0)
        self.assertEqual(resumed.pending("peer")[0].body, NEW)
        self.assertEqual(resumed.pending("unseen"), [])

    def test_same_session_write_and_delayed_delivery(self):
        self.delivery.observe("reader", self.v1)
        publish(self.store, "live.md", NEW, "reader-wrote")
        # A save (even the reader's own) does not prove the new body entered its context.
        first, = self.delivery.pending("reader")
        self.assertEqual(first.body, NEW)
        publish(self.store, "live.md", "Third revision", "rev3")
        self.assertEqual(self.delivery.observe("delayed", self.v1), 1)
        latest, = self.delivery.pending("delayed")
        self.assertEqual((latest.previous_revision, latest.revision), (1, 3))
        self.assertEqual(self.delivery.acknowledge("reader", [first.token]), 1)
        newer, = self.delivery.pending("reader")
        self.assertEqual((newer.previous_revision, newer.revision), (2, 3))
        self.delivery.observe("reader", read_frame(self.store, "live.md"))
        self.assertEqual(self.delivery.pending("reader"), [])

    def test_new_offer_replaces_stale_offer_and_oversize_requires_read(self):
        self.delivery.observe("reader", self.v1)
        publish(self.store, "publisher.md", NEW, "rev2")
        prior, = self.delivery.pending("reader")
        publish(self.store, "publisher.md", "ø" * MAX_BODY_BYTES, "rev3")
        current, = self.delivery.pending("reader")
        self.assertIsNone(current.body)
        self.assertIsNone(current.token)
        self.assertEqual(current.revision, 3)
        # A prior acknowledged v2 does not clear the v3 reread.
        self.assertEqual(self.delivery.acknowledge("reader", [prior.token]), 1)
        self.assertEqual(self.delivery.pending("reader")[0].revision, 3)
        self.delivery.observe("reader", read_frame(self.store, "live.md"))
        self.assertEqual(self.delivery.pending("reader"), [])

    def test_mapped_cat_preserves_delivered_revision_after_head_changes(self):
        path = self.path.parent / "approved notes.md"
        original = self.store.render("live.md")
        path.write_text(original)
        command = shlex.join(["cat", str(path)])
        paths = {str(path): "live.md"}
        publish(self.store, "publisher.md", NEW, "rev2")
        path.write_text(self.store.render("live.md"))
        response = handle(self.delivery, self.tool_event(original, command=command), paths=paths)
        self.assertIn(NEW, json.dumps(response))
        correction, = self.delivery.pending("reader")
        self.assertEqual((correction.previous_revision, correction.revision), (1, 2))

    def test_mapped_cat_rejects_incomplete_ambiguous_and_unmapped_output(self):
        path = self.path.parent / "approved.md"
        alias = self.path.parent / "alias.md"
        original = self.store.render("live.md")
        path.write_text(original)
        command = shlex.join(["cat", str(path)])
        paths = {str(path): "live.md", str(alias): "live.md"}
        cases = [(command, original.rstrip()), (command, original[8:]),
                 (command + " | head", original), (command + "; true", original),
                 (command + " " + str(path), original), ("cat approved.md", original),
                 (command, self.store.render("publisher.md"))]
        try:
            alias.symlink_to(path)
        except OSError:
            pass  # Some Windows configurations require link-creation privileges.
        else:
            cases.append((shlex.join(["cat", str(alias)]), original))
        publish(self.store, "publisher.md", NEW, "rev2")
        for rejected, output in cases:
            with self.subTest(command=rejected, response=output[:20]):
                event = self.tool_event(output, command=rejected)
                self.assertIsNone(handle(self.delivery, event, paths=paths))
                self.assertEqual(self.delivery.pending("reader"), [])

    def test_new_stale_cat_warns_without_regressing_acknowledged_revision(self):
        self.store.create_document("mixed.md", [Text("Live\n"), Ref(BLOCK),
                                                  Text("\nHistorical\n"), Ref(BLOCK, 1)])
        path = self.path.parent / "mixed.md"
        v1 = self.store.render("mixed.md")
        path.write_text(v1)
        base = self.tool_event(v1, command=shlex.join(["cat", str(path)]))
        paths = {str(path): "mixed.md"}
        first_event = base | {"tool_use_id": "first"}
        self.assertIsNone(handle(self.delivery, first_event, paths=paths))
        publish(self.store, "publisher.md", NEW, "revision-2")
        first, = self.delivery.pending("reader")
        self.assertEqual(self.delivery.acknowledge("reader", [first.token]), 1)
        self.assertIsNone(handle(self.delivery, first_event, paths=paths))
        self.assertIsNone(handle(self.delivery, base, paths=paths))  # Identity unavailable.

        stale = base | {"tool_use_id": "genuinely-new"}
        notice = handle(self.delivery, stale, paths=paths)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("new tool read reintroduced an older live revision", notice)
        self.assertIn("pins of the same block ID", notice)
        reminder, = self.delivery.pending("reader")
        self.assertEqual((reminder.previous_revision, reminder.revision, reminder.stale_read_revision),
                         (2, 2, 1))
        self.assertEqual(reminder.body, NEW)
        self.assertNotEqual(first.token, reminder.token)
        resumed = ActiveDelivery(Store(self.path))
        self.assertEqual(handle(resumed, stale, paths=paths)["hookSpecificOutput"]["additionalContext"], notice)
        self.assertEqual(resumed.acknowledge("reader", [first.token]), 0)
        self.assertEqual(resumed.acknowledge("reader", [reminder.token]), 1)
        self.assertIsNone(handle(resumed, stale, paths=paths))

        current = self.store.render("mixed.md")
        self.assertIn(OLD, current)
        self.assertIn(NEW, current)
        self.assertIsNone(handle(resumed, base | {"tool_use_id": "mixed-v2", "tool_response": current},
                                 paths=paths))
        self.assertEqual(resumed.pending("reader"), [])

    def test_fresh_stale_read_invalidates_earlier_warning_token(self):
        self.delivery.observe("reader", self.v1, event_id="original")
        publish(self.store, "publisher.md", NEW, "rev2")
        first, = self.delivery.pending("reader")
        self.delivery.acknowledge("reader", [first.token])
        self.delivery.observe("reader", self.v1, event_id="fresh")
        warning, = self.delivery.pending("reader")
        self.delivery.observe("reader", self.v1, event_id="fresher")
        self.assertEqual(self.delivery.acknowledge("reader", [warning.token]), 0)
        replacement, = self.delivery.pending("reader")
        self.assertNotEqual(warning.token, replacement.token)
        self.assertEqual(replacement.stale_read_revision, 1)
        self.delivery.observe("reader", read_frame(self.store, "live.md"), event_id="current")
        self.assertEqual(self.delivery.pending("reader"), [])
        self.assertEqual(self.delivery.acknowledge("reader", [replacement.token]), 0)

    def test_compaction_shaped_event_does_not_establish_context_retention(self):
        self.delivery.observe("reader", self.v1, event_id="before-compaction")
        publish(self.store, "publisher.md", NEW, "rev2")
        self.assertIsNone(handle(self.delivery, {"session_id": "reader", "hook_event_name": "PostCompact"}))
        # The durable subscription uses the session id. This simulated event tells us
        # nothing about which original messages actually remain in the model's context.
        wake = handle(self.delivery, {"session_id": "reader", "hook_event_name": "UserPromptSubmit"})
        self.assertIn(NEW, wake["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.delivery.pending("different-session"), [])

    def test_bounded_batch_exposes_remaining_updates_after_ack(self):
        documents = []
        for index in range(BATCH_SIZE + 1):
            block, doc = f"blk_{index:026X}", f"batch-{index}.md"
            self.store.create_block(block, OLD)
            self.store.create_document(doc, [Ref(block)])
            documents.append(doc)
            self.delivery.observe("reader", read_frame(self.store, doc))
        for each in documents:
            publish(self.store, each, NEW, each)
        batch = self.delivery.pending("reader")
        self.assertEqual(len(batch), BATCH_SIZE)
        self.assertEqual(batch, self.delivery.pending("reader"))
        self.assertEqual(self.delivery.acknowledge("reader", [item.token for item in batch]), BATCH_SIZE)
        last, = self.delivery.pending("reader")
        self.assertNotIn(last.block_id, {each.block_id for each in batch})
        self.assertEqual(self.delivery.acknowledge("reader", [last.token]), 1)
        self.assertEqual(self.delivery.pending("reader"), [])

    def test_generated_hook_and_reader_cli(self):
        def run(command, input=None):
            return subprocess.run(shlex.split(command), text=True, input=input, cwd=self.path.parent,
                                  capture_output=True, check=True).stdout

        read = read_command(self.path, "live.md")
        settings = hook_settings(self.path)
        after_tool = settings["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
        wake = settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        self.assertEqual(run(read), self.v1)
        self.assertEqual(run(after_tool, json.dumps(self.tool_event(run(read), command=read))), "")
        publish(self.store, "publisher.md", NEW, "rev2")
        payload = run(wake, json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "reader"}))
        self.assertIn(NEW, payload)
        correction, = self.delivery.pending("reader")
        ack = ack_command([correction.token])
        self.assertEqual(run(after_tool, json.dumps(self.tool_event(run(ack), command=ack))), "")
        self.assertEqual(self.delivery.pending("reader"), [])

    def test_unrelated_commands_cannot_enroll_a_read(self):
        for command in ["cat live.md", read_command(self.path, "archive.md"),
                        read_command(self.path, "live.md") + " | head"]:
            self.assertIsNone(handle(self.delivery, self.tool_event(self.v1, command=command)))
        publish(self.store, "publisher.md", NEW, "rev2")
        self.assertEqual(self.delivery.pending("reader"), [])


if __name__ == "__main__":
    unittest.main()
