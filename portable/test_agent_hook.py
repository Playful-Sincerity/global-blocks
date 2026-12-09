from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portable.agent_hook import reminder
from portable.engine import Ref, Store, Text


class HookTests(unittest.TestCase):
    def test_candidate_filters_and_connected_body(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "store"
            store = Store(path)
            key = "blk_" + "C" * 26
            body = "The observatory opens on Friday."
            store.create_block(key, body)
            store.create_document("brief", [Text("Text\n"), Ref(key)])
            def event(text, doc="brief.md"):
                return dict(tool_name="Write", tool_input=dict(file_path=doc, content=text))
            self.assertIn(key, str(reminder(path, event(body))))
            self.assertIn("changing fact", str(reminder(path, event("The owner is Mira."))))
            self.assertIsNone(reminder(path, event(store.render("brief"))))
            self.assertIsNone(reminder(path, event(body, "app.py")))
            self.assertIsNone(reminder(path, event("A quiet night.")))
