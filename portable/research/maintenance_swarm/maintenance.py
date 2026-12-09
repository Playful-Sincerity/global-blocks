"""Replay two downstream documentation releases against pinned upstream Git objects."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from portable.engine import Ref, Store, Text

REV = "8a737e727ac5ab2f1d4cf5876720ed276dc8dc4b"
BLOCK = "blk_" + "A" * 26
GUIDE = "docs/guides/using_black_with_other_tools.md"
STYLE = "docs/the_black_code_style/current_style.md"
BASICS = "docs/usage_and_configuration/the_basics.md"
EDITOR = "docs/integrations/editors.md"
MANAGED = (GUIDE, STYLE, BASICS, EDITOR)
VALUES = (88, 99, 110)
# A line-level gold map independently transcribed from the upstream review.
GOLD = {GUIDE: (49, 88, 147, 158, 196, 231, 246, 261, 266, 267, 279, 289, 299),
        STYLE: (140,), BASICS: (65,), EDITOR: (228,)}
FIELD = re.compile(r"(?<!\w)88(?!\w)")
RULE = "[Black's 10% rule](labels/line-length)."
NEW_RULE = "the formatter's default when the base is set as shown below."


def corpus(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args])
    names = git("ls-tree", "-r", "--name-only", REV).decode().splitlines()
    return {name: git("show", f"{REV}:{name}").decode() for name in names
            if name in {"README.md", "CHANGES.md"} or name.startswith("docs/") and name.endswith(".md")}


def gold_doc(name, original, n):
    if n == 88:
        return original
    lines = original.splitlines(keepends=True)
    for i in GOLD.get(name, ()):
        assert "88" in lines[i-1]
        lines[i-1] = lines[i-1].replace("88", str(n))
    if name == STYLE:
        lines[140] = ("per line, which happens to be " + {99:"23.75%",110:"37.5%"}[n]
                      + " over 80. The original 88-character default was found to produce\n")
    if name == GUIDE:
        lines[212] = NEW_RULE + "\n"
        lines[218] = "max-line-length = " + {99:"90",110:"100"}[n] + "\n"
    return "".join(lines)


def digest(text):
    return sha256(text.encode()).hexdigest()


def lossless_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def is_live(name, line):
    if name == GUIDE:
        return True
    return {"docs/integrations/editors.md": "g:black_linelength",
            BASICS: "How many characters per line to allow.", STYLE: "_Black_ defaults to"}.get(
                name, "\0") in line


def ancillary(name, text, old, new):
    if name == STYLE:
        before = f"{(old-80)*100/80:g}% over 80."
        after = f"{(new-80)*100/80:g}% over 80."
        assert text.count(before) == 1
        text = text.replace(before, after)
        if old == 88:
            text = text.replace("This number was found to produce", "The original 88-character default was found to produce")
    if name == GUIDE:
        before = "max-line-length = " + str(old*10//11) + "\nextend-select = B950"
        after = "max-line-length = " + str(new*10//11) + "\nextend-select = B950"
        assert text.count(before) == 1
        text = text.replace(before, after)
        if old == 88:
            assert RULE in text
            text = text.replace(RULE, NEW_RULE)
    return text


def update_literal(name, original, old, new):
    # Save and reuse the vetted scope. Preserve numeric boundaries and fixed examples.
    pattern = re.compile(r"(?<!\w)" + str(old) + r"(?!\w)")
    return "".join(pattern.sub(str(new), line) if is_live(name, line) else line
                   for line in original.splitlines(keepends=True))


def parts(name, doc):
    previous_end = 0
    index = 0
    for line in doc.splitlines(keepends=True):
        if is_live(name, line):
            for m in FIELD.finditer(line):
                begin, end = index + m.start(), index + m.end()
                yield Text(doc[previous_end:begin])
                yield Ref(BLOCK)
                previous_end = end
        index += len(line)
    yield Text(doc[previous_end:])


def timed(fn):
    start = perf_counter_ns()
    val = fn()
    return val, (perf_counter_ns() - start) / 1e6


def one(arm, docs, expected, root, capture=None):
    for name, body in docs.items():
        lossless_write(root/name, body)
    managed = None
    events = []

    def setup():
        nonlocal managed
        matched = subprocess.check_output(["rg", "-n", "--no-heading", "-e",
            r"\b88\b|10%|B950", "--glob", "*.md", "."], cwd=root).decode().splitlines()
        if arm == "blocks":
            managed = Store(root/"gb.sqlite")
            managed.create_block(BLOCK, "88")
            managed.create_document("authority", [Ref(BLOCK)])
            for name in MANAGED:
                managed.create_document(name, parts(name, docs[name]))
        return len(matched)
    hits, setup_ms = timed(setup)
    def apply(old, new):
        if arm == "blocks":
            view = managed.open("authority")
            before = "\n" + str(old) + "\n"
            assert view.text.count(before) == 1
            saved = managed.save(view.token, view.text.replace(before,"\n"+str(new)+"\n"), f"v{new}")
            assert saved.updated_block[0] == BLOCK
            for name in (STYLE, GUIDE):
                view = managed.open(name)
                managed.save(view.token, ancillary(name, view.text, old, new),f"{new}:{name}")
        else:
            for name in MANAGED:
                path = root/name
                before = path.read_bytes().decode()
                after = ancillary(name, update_literal(name, before, old, new), old, new)
                path.write_bytes(after.encode())
    for i, n in enumerate(VALUES):
        update_ms = 0 if not i else timed(lambda: apply(VALUES[i-1], n))[1]
        def check():
            for name in docs:
                body = (managed.render(name, plain=True) if managed and name in MANAGED
                        else (root/name).read_bytes().decode())
                assert digest(body) == expected[n][name], (arm, name, n)
        _, check_ms = timed(check)
        if capture is not None:
            capture(n, {name: (managed.render(name) if managed else (root/name).read_bytes().decode())
                        for name in MANAGED})
        events.append({"release": n, "edit_ms": update_ms, "verify_ms": check_ms})
    return dict(arm=arm, setup_ms=setup_ms, candidate_lines=hits, stages=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    docs, load_ms = timed(lambda: corpus(args.repo))
    expected = {n:{p:digest(gold_doc(p, txt, n)) for p,txt in docs.items()} for n in VALUES}
    rows = []
    for i in range(8):
        for arm in (("plain", "blocks") if i%2 == 0 else ("blocks", "plain")):
            with TemporaryDirectory() as tmp:
                rows.append(one(arm, docs, expected, Path(tmp)))
    summary = {}
    for arm in ("plain","blocks"):
        group = [r for r in rows if r["arm"] == arm]
        summary[arm] = {"candidate_lines":group[0]["candidate_lines"],"cumulative_ms":
            [round(median(r["setup_ms"] + sum(s["edit_ms"]+s["verify_ms"] for s in r["stages"][:i+1])
                          for r in group), 3) for i in range(3)]}
    print(json.dumps({"revision":REV, "corpus_files":len(docs), "common_git_load_ms":load_ms,
        "direct_occurrences":sum(sum(len(FIELD.findall(docs[p].splitlines()[i-1])) for i in GOLD[p])
                                 for p in GOLD),
        "gold_sha256_by_release":expected,"runs":rows,"summary":summary}, indent=2))


if __name__ == "__main__":
    main()
