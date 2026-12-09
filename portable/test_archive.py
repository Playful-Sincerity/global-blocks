"""Exercise portable archives without a resolver, a store, or a network."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
import unittest
from warnings import catch_warnings, simplefilter
from zipfile import ZipFile, ZipInfo

if __package__:
    from .archive import ArchiveError, read_archive, write_archive
else:
    from archive import ArchiveError, read_archive, write_archive


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = self.root / "report.zip"

    def test_copy_opens_offline_with_exact_text_bases_and_history(self):
        source = self.root / "source"
        offline = self.root / "offline"
        source.mkdir()
        offline.mkdir()
        original = "Original 😀\r\n\t\n"
        edited = "Edited e\u0301\r\n\t\n"
        original_bundle = source / self.bundle.name
        write_archive(
            original_bundle,
            {"notes/é.md": edited, "clean.md": original, "empty.md": ""},
            bases={"notes/é.md": original, "clean.md": original},
            history={"block/v1.txt": original, "block/v2.txt": edited},
        )
        isolated_bundle = Path(shutil.copyfile(original_bundle, offline / self.bundle.name))
        shutil.rmtree(source)

        with ZipFile(isolated_bundle) as generic_reader:
            self.assertEqual(generic_reader.read("documents/notes/é.md"), edited.encode("utf-8"))
            self.assertEqual(generic_reader.read("bases/notes/é.md"), original.encode("utf-8"))
        archive = read_archive(isolated_bundle)
        self.assertEqual(dict(archive.documents), {"notes/é.md": edited, "clean.md": original, "empty.md": ""})
        self.assertEqual(dict(archive.bases), {"notes/é.md": original, "clean.md": original})
        self.assertEqual(dict(archive.history), {"block/v1.txt": original, "block/v2.txt": edited})
        self.assertEqual(archive.dirty_paths, ("notes/é.md",))
        with self.assertRaises(TypeError):
            archive.bases["notes/é.md"] = edited
        self.assertEqual(list(offline.iterdir()), [isolated_bundle])

    def test_unsafe_and_colliding_paths_are_refused_before_publish(self):
        write_archive(self.bundle, {"prior.txt": "Existing"})
        original = self.bundle.read_bytes()
        cases = (
            {"../escape": ""}, {"/abs": ""}, {"folder//name": ""}, {"folder/./name": ""},
            {"C:/file": ""}, {"folder\\file": ""}, {"name\x00extra": ""}, {"CON.txt": ""},
            {"name": "", "name/leaf": ""}, {"A/leaf": "", "a/other": ""},
            {"É": "", "E\u0301": ""},
        )
        for docs in cases:
            with self.subTest(docs=docs), self.assertRaises(ArchiveError):
                write_archive(self.bundle, docs)
            self.assertEqual(self.bundle.read_bytes(), original)
        with self.assertRaises(ArchiveError):
            write_archive(self.bundle, {}, bases={"missing.txt": "Original"})

    def test_duplicate_or_unsafe_zip_members_are_refused(self):
        cases = (
            [("documents/file", b"x"), ("documents/file", b"x")],
            [("documents/../escape", b"x")],
            [("documents/FILE", b"x"), ("documents/file", b"x")],
        )
        for members in cases:
            with self.subTest(members=members):
                with catch_warnings():
                    simplefilter("ignore", UserWarning)
                    self.make_zip(members)
                with self.assertRaises(ArchiveError):
                    read_archive(self.bundle)
        symlink = ZipInfo("documents/link")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.make_zip([(symlink, b"../target")])
        with self.assertRaises(ArchiveError):
            read_archive(self.bundle)

    def test_manifest_must_list_each_exact_ordinary_member(self):
        payload = b"Published"
        member = "documents/file"
        cases = (
            b"{",
            b'{"format":"global-blocks-portable-v1","entries":{},"entries":{}}',
            b'{"format":"unknown","entries":{}}',
            self.manifest({"documents/missing": sha256(payload).hexdigest()}),
            self.manifest({member: "0" * 64}),
            self.manifest({member: []}),
        )
        for manifest in cases:
            with self.subTest(manifest=manifest):
                self.make_zip([(member, payload)], manifest)
                with self.assertRaises(ArchiveError):
                    read_archive(self.bundle)
        invalid = b"\xff"
        self.make_zip([(member, invalid)], self.manifest({member: sha256(invalid).hexdigest()}))
        with self.assertRaises(ArchiveError):
            read_archive(self.bundle)
        base = "bases/orphan"
        self.make_zip([(base, payload)], self.manifest({base: sha256(payload).hexdigest()}))
        with self.assertRaises(ArchiveError):
            read_archive(self.bundle)

    def make_zip(self, members, manifest=None):
        with ZipFile(self.bundle, "w") as archive:
            archive.writestr("manifest.json", self.manifest({}) if manifest is None else manifest)
            for name, payload in members:
                archive.writestr(name, payload)

    @staticmethod
    def manifest(entries):
        return json.dumps({"format": "global-blocks-portable-v1", "entries": entries}).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
