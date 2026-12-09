"""Drive the generated hook command and the managed-save path with ordinary tool events."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from portable.agent_hook import settings
from portable.engine import Conflict, Ref, Store, Text


KEY = "blk_" + "5" * 26
OTHER = "blk_" + "6" * 26
SOURCE = "Collections end at noon."


class PrewriteFlowTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = self.root / "store.sqlite"
        self.store = Store(self.db)
        self.store.create_block(KEY, SOURCE)
        self.store.create_block(OTHER, SOURCE)
        self.store.create_document("source", [Ref(KEY)])
        self.catalog = self.root / "sources.json"
        self.catalog.write_text(json.dumps({
            "blocks": {KEY: {"owner":"Oak", "scope":"depot"}, OTHER:{"owner":"Elm", "scope":"depot"}},
            "documents": {str(self.root / (n+".md")): {"owner":"Oak", "scope":"depot"}
                          for n in ["guide","quote","independent","new"]}}))
        self.command = settings(self.db, catalog=self.catalog)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

    def dispatch(self, name, text, edit=False):
        target = self.root / (name + ".md")
        fields = {"file_path":str(target)}
        if edit:
            fields.update(old_string="Draft placeholder.", new_string=text)
        else:
            fields.update(content=text)
        event = {"hook_event_name":"PreToolUse", "session_id":"disposable", "tool_name":"Edit" if edit else "Write",
                 "tool_input":fields}
        call = subprocess.run(self.command, input=json.dumps(event), shell=True, text=True,
                              capture_output=True, check=True, cwd=self.root)
        if call.stdout.strip():
            return json.loads(call.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        proposed = target.read_text().replace(fields["old_string"], text) if edit else text
        target.write_text(proposed, encoding="utf-8")
        return None

    def test_write_edit_decisions_precede_disk_and_survive_source_change(self):
        for name, text, mode in [("guide","Pickup stops midday.","live"),
                                 ("quote",'> "Collections end at noon."',"pin"),
                                 ("independent","Collections do not end at noon.",None),
                                 ("new","The fleet coordinator is Avery.",None)]:
            path = self.root / (name + ".md")
            path.write_text("Draft placeholder.", encoding="utf-8")
            self.store.create_document(name,[Text("Draft placeholder.")])
            base = self.store.open(name)
            reason = self.dispatch(name,text,edit=(name=="quote"))
            self.assertEqual(path.read_text(),"Draft placeholder.")
            if name == "new":
                self.assertIn("No source found",reason)
            else:
                self.assertIn(KEY,reason)
                self.assertIn("owner_mismatch",reason)
                if name == "independent":
                    self.assertIn("polarity_mismatch",reason)
                if name == "quote":
                    self.assertIn("quotation",reason)
            chosen = f"<!-- gb-use {mode} {KEY} v1 -->{SOURCE}" if mode else text
            self.assertIsNone(self.dispatch(name,chosen,edit=(name=="quote")))
            self.store.save(base.token,path.read_bytes().decode(),"save-"+name)
        base = self.store.open("source")
        self.store.save(base.token,base.text.replace("at noon","at 1 PM"),"change")
        self.assertEqual(self.store.render("guide",plain=True),"Collections end at 1 PM.")
        self.assertEqual(self.store.render("quote",plain=True),SOURCE)
        self.assertEqual(self.store.render("independent",plain=True),"Collections do not end at noon.")
        self.assertEqual(self.store.render("new",plain=True),"The fleet coordinator is Avery.")
        self.assertEqual(self.store.read_block(OTHER),(1,SOURCE))

    def test_changed_source_unknown_id_and_altered_body_refuse_atomic_save(self):
        self.store.create_document("guide",[Text("Original")])
        base = self.store.open("guide")
        src = self.store.open("source")
        self.store.save(src.token,src.text.replace("noon","1 PM"),"advance")
        for key,mode,body in [(KEY,"live",SOURCE),(KEY,"pin","wrong"),("blk_"+"9"*26,"pin",SOURCE)]:
            with self.assertRaises(Conflict):
                self.store.save(base.token,f"<!-- gb-use {mode} {key} v1 -->{body}","attempt"+key+body)
            self.assertEqual(self.store.render("guide",plain=True),"Original")
        example=f"```md\n<!-- gb-use live {KEY} v1 -->{SOURCE}\n```"
        self.store.save(base.token,example,"example")
        self.assertEqual(self.store.render("guide"),example)
