"""Exercise two existing terminal editors against disconnected working copies."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from portable.engine import Ref, Store, Text


def run(*args, stdin=None, status=0):
    proc = subprocess.run(args, input=stdin, capture_output=True, timeout=20)
    if proc.returncode != status:
        raise RuntimeError(f"{args[0]} exited {proc.returncode}: {proc.stderr.decode()}")
    return proc.stdout


def main():
    vim, ed = shutil.which("vim"), shutil.which("ed")
    if not vim or not ed:
        raise SystemExit("This optional trial requires vim and ed on PATH.")
    with TemporaryDirectory() as root:
        path = Path(root)
        db = path / "trial.sqlite"
        store = Store(db)
        block = "blk_" + "5" * 26
        store.create_block(block, "The launch is Thursday.")
        for name in ["notes.md", "brief.md"]:
            store.create_document(name, [Text(f"# {name}\n"), Ref(block), Text("\n")])
        first, second = path / "vim-copy", path / "ed-copy"
        cli = [sys.executable, "-m", "portable.copy"]
        run(*cli, "checkout", db, "notes.md", first)
        run(*cli, "checkout", db, "brief.md", second)
        run(vim, "-Nu", "NONE", "-i", "NONE", "-n", "-es", first / "document.md",
            "-c", "%s/The launch is Thursday/The launch is Friday/", "-c", "wq")
        run(ed, "-s", second / "document.md", stdin=b"/The launch is Thursday/s/Thursday/Monday/\nw\nq\n")
        published = run(*cli, "publish", db, first)
        run(*cli, "publish", db, second, status=3)
        if (store.read_block(block) != (2, "The launch is Friday.")
                or b"The launch is Monday." not in (second / "document.md").read_bytes()
                or b"The launch is Thursday." not in (second / "base.md").read_bytes()
                or run(*cli, "publish", db, first) != published):
            raise RuntimeError("Expected published, original or offline text was lost")
        print("Vim published Friday. ed retained Monday against Thursday. Retrying Vim replayed the receipt.")


if __name__ == "__main__":
    main()
