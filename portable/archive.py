"""Portable UTF-8 copies for offline comparison.

The bundle carries snapshots and their supplied bases. Digests detect accidental
content changes. Authority, authentication and conflict resolution belong to
the caller. The reader validates members in place and never extracts a ZIP.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from types import MappingProxyType
import unicodedata
from zipfile import BadZipFile, ZIP_STORED, ZipFile


_MANIFEST = "manifest.json"
_FORMAT = "global-blocks-portable-v1"
_GROUPS = ("documents", "bases", "history")
_MAX_UNCOMPRESSED = 128 * 1024 * 1024
_MAX_MANIFEST = 4 * 1024 * 1024
_RESERVED_PATH = re.compile(
    r'(^|/)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]) *(?=[./]|$)', re.I,
)
_INVALID_PATH = re.compile(r'[\\:<>"|?*\x00-\x1f\x7f]')
_DIGEST = re.compile(r"[0-9a-f]{64}")


class ArchiveError(ValueError):
    """The archive does not satisfy the portable archive format."""


@dataclass(frozen=True)
class Archive:
    documents: Mapping[str, str]
    bases: Mapping[str, str]
    history: Mapping[str, str]

    @property
    def dirty_paths(self) -> tuple[str, ...]:
        return tuple(sorted(path for path, base in self.bases.items()
                            if self.documents[path] != base))


def _validate_paths(paths: list[str]) -> None:
    files = set()
    directories = {}
    for path in paths:
        if not isinstance(path, str) or _INVALID_PATH.search(path) or _RESERVED_PATH.search(path):
            raise ArchiveError(f"Unsafe archive path: {path!r}")
        components = path.split("/")
        if any(not part or part.endswith((".", " ")) for part in components):
            raise ArchiveError(f"Unsafe archive path: {path!r}")
        for size in range(1, len(components)):
            directory = "/".join(components[:size])
            key = unicodedata.normalize("NFC", directory.casefold())
            if key in files or directories.setdefault(key, directory) != directory:
                raise ArchiveError(f"Colliding archive path: {path!r}")
        key = unicodedata.normalize("NFC", path.casefold())
        if key in files or key in directories:
            raise ArchiveError(f"Colliding archive path: {path!r}")
        files.add(key)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ArchiveError(f"Duplicate manifest key: {key!r}")
        result[key] = value
    return result


def _check_bases(groups: dict) -> None:
    if groups["bases"].keys() - groups["documents"].keys():
        raise ArchiveError("Every base must have a corresponding document")


def write_archive(
    path: str | Path,
    documents: Mapping[str, str],
    *,
    bases: Mapping[str, str] | None = None,
    history: Mapping[str, str] | None = None,
) -> None:
    """Publish a ZIP with rendered documents, optional bases and optional history.

    A base is the original rendered text at the time the corresponding document
    was opened for editing. History keys are caller-chosen relative paths. Copy
    comparison is exact and is available for documents with a supplied base.
    """
    destination = Path(path)
    groups = {
        "documents": dict(documents),
        "bases": dict(bases or {}),
        "history": dict(history or {}),
    }
    _check_bases(groups)
    members = {}
    manifest = {"format": _FORMAT, "entries": {}}
    total_size = 0
    for group, entries in groups.items():
        _validate_paths(list(entries))
        for name, body in entries.items():
            if not isinstance(body, str):
                raise ArchiveError(f"Archive text must be a string: {name!r}")
            try:
                member = f"{group}/{name}"
                if len(member.encode("utf-8")) > 65535:
                    raise ArchiveError(f"Archive path is too long: {name!r}")
                content = body.encode("utf-8")
            except UnicodeError as exc:
                raise ArchiveError(f"Invalid UTF-8 text or path: {name!r}") from exc
            total_size += len(content)
            if total_size > _MAX_UNCOMPRESSED:
                raise ArchiveError("Archive exceeds the uncompressed size limit")
            members[member] = content
            manifest["entries"][member] = sha256(content).hexdigest()

    encoded_manifest = json.dumps(manifest, sort_keys=True).encode("utf-8")
    if len(encoded_manifest) > _MAX_MANIFEST or total_size + len(encoded_manifest) > _MAX_UNCOMPRESSED:
        raise ArchiveError("Archive exceeds the uncompressed size limit")
    with NamedTemporaryFile(dir=destination.parent, prefix=".gb-archive-", delete=False) as temp:
        draft = Path(temp.name)
    try:
        with ZipFile(draft, "w", ZIP_STORED) as bundle:
            bundle.writestr(_MANIFEST, encoded_manifest)
            for member, content in sorted(members.items()):
                bundle.writestr(member, content)
        os.replace(draft, destination)
    finally:
        draft.unlink(missing_ok=True)


def _read_contents(bundle: ZipFile) -> Archive:
    infos = bundle.infolist()
    names = [info.orig_filename for info in infos]
    _validate_paths(names)
    if any(info.orig_filename != info.filename or info.is_dir()
           or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
           or info.flag_bits & 1 or info.compress_type != ZIP_STORED
           or info.compress_size != info.file_size for info in infos):
        raise ArchiveError("ZIP members must be ordinary unencrypted, uncompressed files")
    if _MANIFEST not in names:
        raise ArchiveError("Missing ZIP manifest")
    if (bundle.getinfo(_MANIFEST).file_size > _MAX_MANIFEST
            or sum(info.file_size for info in infos) > _MAX_UNCOMPRESSED):
        raise ArchiveError("Archive exceeds the uncompressed size limit")

    manifest = json.loads(bundle.read(_MANIFEST).decode("utf-8"), object_pairs_hook=_unique_object)
    if (not isinstance(manifest, dict) or manifest.keys() != {"format", "entries"}
            or manifest["format"] != _FORMAT or not isinstance(manifest["entries"], dict)):
        raise ArchiveError("Invalid archive manifest")
    hashes = manifest["entries"]
    if hashes.keys() != set(names) - {_MANIFEST}:
        raise ArchiveError("ZIP members do not match the manifest")
    groups = {group: {} for group in _GROUPS}
    for member, digest in hashes.items():
        group, _, name = member.partition("/")
        if group not in groups or not name or not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise ArchiveError(f"Invalid manifest entry: {member!r}")
        content = bundle.read(member)
        if sha256(content).hexdigest() != digest:
            raise ArchiveError(f"Content digest mismatch: {member!r}")
        groups[group][name] = content.decode("utf-8")
    _check_bases(groups)
    return Archive(**{group: MappingProxyType(entries) for group, entries in groups.items()})


def read_archive(path: str | Path) -> Archive:
    """Return validated UTF-8 bytes as text without writing to the filesystem."""
    try:
        with ZipFile(path) as bundle:
            return _read_contents(bundle)
    except ArchiveError:
        raise
    except (BadZipFile, NotImplementedError, ValueError, RecursionError) as exc:
        raise ArchiveError(f"Invalid portable archive: {exc}") from exc
