"""Exercise exact-base publication in a disposable Git object store.

The conditional update compares commit IDs. A proposal ref preserves an
alternate commit independently of publication. SQLite's save also validates
edit tokens and document/block revisions and records a retry receipt in one
transaction. A Git-based engine would need to implement those application
rules and publish all related state through an authoritative commit/ref.
"""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


CANONICAL = "refs/heads/canonical"
PROPOSALS = ("refs/proposals/editor-a", "refs/proposals/editor-b")
BASE = b"Shared block v1\n"
CANDIDATES = (b"Revision from editor A\n", b"Revision from editor B\n")


def trial(directory: Path) -> dict:
    executable = shutil.which("git")
    if executable is None:
        raise RuntimeError("The Git executable is required")
    repository = directory / "trial.git"
    environment = {
        "HOME": str(directory),
        "XDG_CONFIG_HOME": str(directory),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Global Blocks trial",
        "GIT_COMMITTER_NAME": "Global Blocks trial",
        "GIT_AUTHOR_EMAIL": "trial@example.invalid",
        "GIT_COMMITTER_EMAIL": "trial@example.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        "LC_ALL": "C",
    }

    def git(*args: str, data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [executable, "-c", "core.hooksPath=/dev/null", *args],
            cwd=directory, env=environment, input=data, capture_output=True, check=check,
        )

    git("init", "--quiet", "--bare", "--template=", str(repository))

    def repo(*args: str, data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
        return git("--git-dir", str(repository), *args, data=data, check=check)

    def commit(body: bytes, message: str, parent: str | None = None) -> str:
        blob = repo("hash-object", "-w", "--stdin", data=body).stdout.strip()
        tree = repo("mktree", data=b"100644 blob " + blob + b"\tblock.txt\n").stdout.decode().strip()
        ancestry = () if parent is None else ("-p", parent)
        return repo("commit-tree", tree, *ancestry, "-m", message).stdout.decode().strip()

    base = commit(BASE, "Initial block")
    repo("update-ref", CANONICAL, base, "0" * len(base))
    candidates = tuple(commit(body, ref, base) for body, ref in zip(CANDIDATES, PROPOSALS, strict=True))
    for ref, candidate in zip(PROPOSALS, candidates, strict=True):
        repo("update-ref", ref, candidate, "0" * len(base))
        if repo("rev-parse", f"{ref}^").stdout.decode().strip() != base:
            raise RuntimeError(f"Candidate {ref} did not use the original base")

    repo("update-ref", CANONICAL, candidates[0], base)
    rejected = repo("update-ref", CANONICAL, candidates[1], base, check=False)
    canonical = repo("rev-parse", CANONICAL).stdout.decode().strip()
    alternate = repo("rev-parse", PROPOSALS[1]).stdout.decode().strip()
    retained = repo("show", f"{PROPOSALS[1]}:block.txt").stdout
    published = repo("show", f"{CANONICAL}:block.txt").stdout
    if (rejected.returncode == 0 or canonical != candidates[0] or alternate != candidates[1]
            or retained != CANDIDATES[1] or published != CANDIDATES[0]):
        raise RuntimeError("Conditional publication or proposal preservation failed")

    return {
        "git": git("--version").stdout.decode().strip(),
        "base": base,
        "published": {"ref": CANONICAL, "commit": canonical, "exact_payload": True},
        "stale_attempt": {
            "expected": base,
            "proposed": candidates[1],
            "exit_status": rejected.returncode,
            "message": rejected.stderr.decode().strip(),
        },
        "preserved_proposal": {"ref": PROPOSALS[1], "commit": alternate, "exact_payload": True},
    }


def main() -> None:
    with TemporaryDirectory(prefix="gb-git-trial-") as directory:
        print(json.dumps(trial(Path(directory)), indent=2))


if __name__ == "__main__":
    main()
