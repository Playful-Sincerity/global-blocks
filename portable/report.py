"""Render the verified demo outcome as a standalone engineering log."""
from html import escape
from pathlib import Path


def write_report(target: Path, *, block_id: str, base: str, current: str,
                 proposal: str, documents: dict[str, str]) -> None:
    cards = []
    for name, text in sorted(documents.items()):
        mode = "Pinned at v1" if name == "minutes.md" else "Live at v2"
        cards.append(f'<article><small>{mode}</small><h3>{escape(name)}</h3>'
                     f'<p>{escape(text.strip().splitlines()[-1])}</p></article>')
    stages = []
    for label, content in [("Base · v1", base), ("Published · v2", current),
                           ("Offline proposal", proposal)]:
        stages.append(f'<div><small>{label}</small><strong>{escape(content)}</strong></div>')
    target.write_text("""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Global Blocks · Local filesystem experiment</title><style>
*{box-sizing:border-box}body{margin:0;background:#191616;color:#f5efe4;font:16px/1.5 system-ui,sans-serif}
main{max-width:1060px;margin:auto;padding:clamp(24px,6vw,72px)}header{border-bottom:1px solid #766554;padding-bottom:28px}
small{font:600 .79rem/1.5 ui-monospace,monospace;letter-spacing:.045em;color:#f2c68e}
h1,h2,h3{font:normal 2rem/1.12 Georgia,serif}h1{font-size:clamp(2.7rem,7vw,5.1rem);margin:14px 0}
h2{margin:32px 0 14px}h3{margin:12px 0 8px;font-size:1.6rem}p{max-width:68ch}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:13px}
article{background:#f3eadc;color:#271d1b;border-top:6px solid #85454a;padding:20px;border-radius:3px}
article small{color:#744144}article p{margin:0}.versions div{border-left:2px solid #ad8053;padding:7px 15px}
strong{display:block;font-family:Georgia,serif;font-size:1.1rem;margin-top:6px;font-weight:normal}
code{overflow-wrap:anywhere}.source{color:#dfc5ac}@media(max-width:700px){section{grid-template-columns:1fr}}
</style><main><header><small>GLOBAL BLOCKS / ENGINEERING LOG</small>
<h1>One edit, three documents.</h1><p>Meeting notes and the project brief share a live date.
The approved minutes preserve the date the team originally saw.</p></header>
<h2>After publishing Friday</h2><section>""" + "".join(cards) +
        '</section><p class="source">Shared block <code>' + escape(block_id) +
        '</code></p><h2>When the offline copy comes back</h2><section class="versions">' +
        "".join(stages) + '</section><p>The offline proposal started from Thursday. The store '
        'kept Friday as the published date and the review archive retained all three versions.</p>'
        '<p class="source">Generated from the local demo after verifying the save receipt, '
        'the reopened documents, the conflicting save and the offline archive.</p></main></html>\n',
        encoding="utf-8")
