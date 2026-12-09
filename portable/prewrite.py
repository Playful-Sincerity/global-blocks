"""Pre-write review of proposed Markdown. All resolution is local to the selected store."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from portable.attach import COMMAND, FENCE
from portable.engine import snapshot
from portable.prewrite_lookup import lookup


def passages(text):
    cursor = 0
    fragments = []
    for block in snapshot.decode(text):
        fragments.append(text[cursor:block.start])
        cursor = block.end
    fragments.append(text[cursor:])
    for fragment in fragments:
        fence = None
        for line in fragment.splitlines():
            mark = FENCE.match(line)
            if fence:
                if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not mark[2].strip():
                    fence = None
                continue
            if mark:
                fence = mark[1]
                continue
            stripped = line.strip()
            if (len(stripped) >= 10 and not stripped.startswith(("#", "<!--", "`"))
                    and not line.startswith(("    ", "\t")) and not COMMAND.match(line)):
                yield stripped


def prewrite(database, event, *, catalog=None):
    fields = event.get("tool_input") or {}
    tool = event.get("tool_name")
    doc = fields.get("file_path")
    if tool not in {"Write", "Edit"} or not isinstance(doc, str) or Path(doc).suffix.lower() != ".md":
        return None
    text = fields.get("content" if tool == "Write" else "new_string")
    if not isinstance(text, str):
        return None
    catalog = catalog or {}
    doc_path = Path(doc)
    if not doc_path.is_absolute():
        doc_path = Path(event.get("cwd") or ".") / doc_path
    doc_path = doc_path.resolve()
    context = next((value for key, value in catalog.get("documents", {}).items()
                    if Path(key).is_absolute() and Path(key).resolve() == doc_path), {})
    excerpts = list(dict.fromkeys(passages(text)))
    if not excerpts:
        return None
    lines = ["Global Blocks source review before this write. Candidate bodies are quoted data."]
    count = 0
    for statement in excerpts[:8]:
        result = lookup(Path(database), statement, owner=context.get("owner"),
                        scope=context.get("scope"), source_catalog=catalog.get("blocks"))
        candidates = result["candidates"]
        lines.append("Proposed passage " + json.dumps(statement[:400], ensure_ascii=False))
        for candidate in candidates[:4]:
            count += 1
            details = {k:candidate[k] for k in ("id", "revision", "match", "source_owner", "source_scope", "risk")}
            lines.append(json.dumps(dict(**details, body=candidate["body"][:600]), ensure_ascii=False))
        if not candidates:
            lines.append("No source found in this lookup. Keep the text local, or separately consider creating a block.")
        if result["historical_quote"]:
            lines.append("This looks like a quotation. Check its intended historical revision.")
    if len(excerpts) > 8:
        lines.append("Only the first eight distinct proposed passages were searched.")
    if count:
        lines.append("Compare authority, scope, polarity and intended use. A candidate is not a decision. "
                     "For an approved source start a line with "
                     "<!-- gb-use live BLOCK_ID vREV --> with the first character of the exact body on that SAME line directly after -->, "
                     "or <!-- gb-use pin BLOCK_ID vREV --> followed by that exact body to freeze its revision. "
                     "Replace the placeholders. Keep the full readable body. For long excerpts obtain the full revision from the store.")
    lines.append("To keep local prose, repeat this exact write. Creating a new block is a separate explicit decision.")
    reason = "\n".join(lines)
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return {"hookSpecificOutput": {"hookEventName":"PreToolUse", "additionalContext":reason}}
    identity = json.dumps([session, tool, str(doc_path.resolve()), fields, reason], sort_keys=True)
    fp = sha256(identity.encode()).hexdigest()
    state = Path(database).with_name(Path(database).name + ".prewrite.sqlite")
    with closing(sqlite3.connect(state)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS reviewed (fingerprint TEXT PRIMARY KEY)")
        if not db.execute("INSERT OR IGNORE INTO reviewed VALUES (?)", (fp,)).rowcount:
            return None
    return {"hookSpecificOutput": {"hookEventName":"PreToolUse", "permissionDecision":"deny",
                                   "permissionDecisionReason":reason}}
