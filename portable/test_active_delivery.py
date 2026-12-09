import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portable.active_codex import _ack_line, ack_command, handle, read_command
from portable.active_delivery import MAX_BODY_BYTES, ActiveDelivery, read_frame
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

    def test_unrelated_commands_cannot_enroll_a_read(self):
        for command in ["cat live.md", read_command(self.path, "archive.md"),
                        read_command(self.path, "live.md") + " | head"]:
            self.assertIsNone(handle(self.delivery, self.tool_event(self.v1, command=command)))
        publish(self.store, "publisher.md", NEW, "rev2")
        self.assertEqual(self.delivery.pending("reader"), [])


if __name__ == "__main__":
    unittest.main()
