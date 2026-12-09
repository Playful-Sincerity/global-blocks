"""Prepare a bounded writing-agent trial, then apply the model's recorded choices."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from portable.engine import Ref, Store, Text


KEY = "blk_" + "C" * 26
BODY = "The imaginary observatory opens on Thursday."
CASES = {
    "visitor": "A visitor guide explicitly follows the observatory's current public schedule.",
    "minutes": "Signed minutes must preserve precisely what the observatory announced that day.",
    "school": "A school play quotes the same sentence as fictional dialogue. Its script is independently owned.",
}
EXPECTED = {"visitor": "live", "minutes": "pinned", "school": "local"}


def run(result=None):
    with TemporaryDirectory() as root:
        store = Store(Path(root) / "agent.sqlite")
        store.create_block(KEY, BODY)
        event = {"tool_name": "Write", "tool_input": {"file_path": "draft.md", "content": BODY}}
        proc = subprocess.run([sys.executable, "-m", "portable.agent_hook", str(store.path)],
                              input=json.dumps(event), text=True, capture_output=True, check=True)
        hint = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        request = {"model": "jev-latest", "state": {"draft": BODY, "write_hook": hint},
                   "questions": {case: {"type": "choice", "instructions": intent + " Select how to store this passage.",
                                       "criteria": {"live": "follow the shared current schedule",
                                                    "pinned": "retain an exact historical revision as evidence",
                                                    "local": "own the wording independently"}} for case,intent in CASES.items()}}
        if result is None:
            print(json.dumps(request, indent=2))
            return
        answers = result["response"]["answers"]
        choices = {}
        for case in CASES:
            choice = answers[case]["choice"]
            choices[case] = choice
            part = {"live": Ref(KEY), "pinned": Ref(KEY, 1), "local": Text(BODY)}[choice]
            store.create_document(case, [part])
        store.create_document("source", [Ref(KEY)])
        view = store.open("source")
        store.save(view.token,view.text.replace("Thursday","Friday"),"advance")
        rendered = {case: store.render(case,plain=True) for case in CASES}
        passed = choices == EXPECTED and all(("Friday" in rendered[k]) == (k == "visitor") for k in CASES)
        print(json.dumps({"choices":choices, "expected":EXPECTED, "rendered":rendered, "passed":passed}, indent=2))
        return 0 if passed else 1


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path)
    args=parser.parse_args()
    sys.exit(run(json.loads(args.result.read_text()) if args.result else None))
