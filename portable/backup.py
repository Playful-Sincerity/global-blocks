"""Create a private backup of a local Global Blocks Store.

Run `python3 -m portable.backup STORE NEW_ZIP`. A ZIP viewer can open the
connected UTF-8 files under documents/. The manifest maps filenames to
document identities. The store.sqlite member carries private local content,
including historical revisions, edit bases and save receipts. Keep the bundle
and any recovered store private.

Recover a trusted backup into a fresh private directory:
    mkdir -m 700 recovered
    (umask 077; unzip -n backup.zip store.sqlite -d recovered)
Use recovered/store.sqlite as the new Store. Restore the database image as a
unit, since the rendered documents serve as readable copies.
"""

import argparse
from contextlib import closing
import json
import os
import subprocess
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .engine import Store


FORMAT = "global-blocks-private-backup-v1"
DATABASE_MEMBER = "store.sqlite"
TABLES = {"blocks", "block_revisions", "documents", "edit_bases", "saves"}


def _freeze(source: Path, frozen: Path) -> None:
    source_uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as live:
        with closing(sqlite3.connect(frozen)) as snapshot:
            live.backup(snapshot)
            snapshot.execute("PRAGMA journal_mode = DELETE")
            tables = {
                row[0] for row in snapshot.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
            }
            if not TABLES <= tables:
                raise ValueError("Source is missing Global Blocks Store tables")
    frozen.chmod(0o600)


def _private_archive(path: Path) -> None:
    if os.name != "nt":
        return  # NamedTemporaryFile created the archive with mode 0600.
    # Protect the empty file before writing any content; hard links keep its DACL.
    script = ("$ErrorActionPreference='Stop'; "
              "$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
              "$acl=New-Object System.Security.AccessControl.FileSecurity; "
              "$acl.SetSecurityDescriptorSddlForm('D:P(A;;FA;;;' + $sid + ')'); "
              "[System.IO.File]::SetAccessControl($env:GB_BACKUP_TEMP, $acl)")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   env={**os.environ, "GB_BACKUP_TEMP": str(path.resolve())}, check=True)


def create_backup(source: str | Path, destination: str | Path) -> None:
    """Publish a new private ZIP. An existing destination raises FileExistsError."""
    source, destination = Path(source), Path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(f"Backup destination already exists: {destination}")

    with TemporaryDirectory(prefix="gb-private-backup-") as directory:
        frozen = Path(directory) / DATABASE_MEMBER
        _freeze(source, frozen)
        store = Store(frozen)
        documents = {
            f"documents/{index:06}.md": identity
            for index, identity in enumerate(store.list_documents(), start=1)
        }
        manifest = {"format": FORMAT, "database": DATABASE_MEMBER, "documents": documents}

        with NamedTemporaryFile(dir=destination.parent, prefix=".gb-private-backup-", delete=False) as temp:
            draft = Path(temp.name)
        try:
            _private_archive(draft)
            with ZipFile(draft, "w", ZIP_DEFLATED) as bundle:
                bundle.writestr("manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
                bundle.write(frozen, DATABASE_MEMBER)
                for member, identity in documents.items():
                    bundle.writestr(member, store.render(identity).encode("utf-8"))
            # The completed draft and its public name are on the same filesystem.
            # A hard link atomically takes the name only while it is unused.
            os.link(draft, destination)
        finally:
            draft.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a private backup containing a database image and UTF-8 document copies.",
    )
    parser.add_argument("store", metavar="STORE", type=Path)
    parser.add_argument("destination", metavar="NEW_ZIP", type=Path)
    args = parser.parse_args()
    try:
        create_backup(args.store, args.destination)
    except (OSError, sqlite3.Error, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
