"""Local source suggestions for an author considering a new passage.

Text evidence never authorizes a live link. Owner and scope comparisons use
only the optional caller-supplied catalog. The normalization vocabulary is
deliberately small, and lexical proximity is merely a search hint.
"""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing
from pathlib import Path
import re
import sqlite3


_CLOCK = re.compile(r"\b(0?[1-9]|1[0-2])(?::([0-5][0-9]))?\s*([ap])\.?m\.?(?!\w)")
_NEAR_WORDS = (
    (r"\b(?:noon|midday)\b", "12:00"),
    (r"\b(?:pick[ -]?ups?|collections?)\b", "pickup"),
    (r"\b(?:closes?|ends?|stops?)\b", "end"),
    (r"\b(?:a|one|1) day\b|\b24 hours?\b", "24_hours"),
    (r"\b(?:expires|expiration)\b", "expire"),
)
_WORDS = re.compile(r"\d{1,2}:\d{2}|\w+")
_STOP = set("a an and are as at be by for from in is it of on or that the this to was were with".split())
_NEGATIVE = re.compile(
    r"\b(?:no|not|never|without|forbidden|prohibited|cannot)\b|n['’]t\b", re.I,
)
_PERMISSION = re.compile(r"\b(?:may|permitted|allowed|optional)\b", re.I)
_OBLIGATION = re.compile(r"\b(?:must|required|mandatory)\b", re.I)
_QUOTE_CONTEXT = re.compile(r"^(?:historical quote|historical quotation|archived quote)\s*:\s*", re.I)


def _clock(match: re.Match) -> str:
    hour = int(match[1]) % 12 + (12 if match[3] == "p" else 0)
    return f"{hour:02}:{int(match[2] or '0'):02}"


def _terms(text: str) -> tuple[str, ...]:
    normalized = _CLOCK.sub(_clock, text.casefold())
    for pattern, replacement in _NEAR_WORDS:
        normalized = re.sub(pattern, replacement, normalized)
    return tuple(word for word in _WORDS.findall(normalized) if word not in _STOP)


def _quote(text: str) -> tuple[bool, str]:
    lines = text.splitlines()
    if lines and all(line.lstrip().startswith(">") for line in lines):
        return True, "\n".join(line.lstrip()[1:].lstrip() for line in lines).strip()
    unprefixed = _QUOTE_CONTEXT.sub("", text)
    if len(unprefixed) >= 2 and (unprefixed[0], unprefixed[-1]) in {('"', '"'), ("“", "”")}:
        return True, unprefixed[1:-1].strip()
    return text != unprefixed, unprefixed


def _metadata_risk(field: str, requested: str | None, known: str | None) -> list[str]:
    requested = requested.strip() if requested else None
    known = known.strip() if known else None
    if not known:
        return [f"source_{field}_unknown"]
    if not requested:
        return [f"requested_{field}_unknown"]
    if requested.casefold() != known.casefold():
        return [f"{field}_mismatch"]
    return []


def _polarity_risk(query: str, body: str) -> list[str]:
    if bool(_NEGATIVE.search(query)) != bool(_NEGATIVE.search(body)):
        return ["possible_polarity_mismatch"]
    query_permission = _PERMISSION.search(query) and _OBLIGATION.search(body)
    source_permission = _PERMISSION.search(body) and _OBLIGATION.search(query)
    return ["possible_obligation_mismatch"] if query_permission or source_permission else []


def _heads(database: Path) -> Iterator[tuple[str, int, str]]:
    # Store construction initializes the schema. A read-only connection avoids
    # that side effect and reads all candidate heads with one SQLite statement.
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""
            SELECT b.id, r.revision, r.body
            FROM blocks AS b JOIN block_revisions AS r
                ON r.block_id = b.id AND r.revision = b.head
            ORDER BY b.id
        """).fetchall()
    yield from rows


def lookup(
    database: Path,
    passage: str,
    *,
    owner: str | None = None,
    scope: str | None = None,
    source_catalog: Mapping[str, Mapping[str, str]] | None = None,
) -> dict:
    return rank_candidates(passage, _heads(database), owner=owner, scope=scope,
                           source_catalog=source_catalog)


def rank_candidates(
    passage: str, rows: Iterable[tuple[str, int, str]], *, owner: str | None = None,
    scope: str | None = None, source_catalog: Mapping[str, Mapping[str, str]] | None = None,
) -> dict:
    """Return candidate text, revisions, and risks for explicit author review.

    The optional catalog is keyed by block ID with optional owner/scope.
    Quote markers suggest fixed usage and always warrant review. Synonyms
    cover a few common hours and scheduling phrases. Creation requires its
    own confirmation regardless of the candidate list. A no-match review is
    required until there is an exact-text candidate with no known review flags.
    """
    if not isinstance(passage, str) or not passage.strip():
        raise ValueError("Lookup requires a nonempty passage")
    historical, statement = _quote(passage.strip())
    if not statement:
        raise ValueError("Lookup requires nonempty statement text")
    query = _terms(statement)
    query_set = set(query)
    catalog = source_catalog or {}
    candidates = []
    for block_id, revision, body in rows:
        source_terms = _terms(body)
        source_set = set(source_terms)
        shared = query_set & source_set
        score = len(shared) / max(1, len(query_set | source_set))
        if statement == body.strip():
            match = "exact_text"
        elif len(query) >= 2 and query == source_terms:
            match = "normalized_text"
        elif len(shared) >= 2 and score >= 0.30:
            match = "lexical"
        else:
            continue

        metadata = catalog.get(block_id, {})
        risk = _metadata_risk("owner", owner, metadata.get("owner"))
        risk.extend(_metadata_risk("scope", scope, metadata.get("scope")))
        risk.extend(_polarity_risk(statement, body))
        if historical:
            risk.append("historical_quote_review")
        if match != "exact_text":
            risk.append("verify_precise_fact")
        candidates.append({
            "id": block_id, "revision": revision, "body": body, "match": match,
            "source_owner": metadata.get("owner"), "source_scope": metadata.get("scope"),
            "risk": risk, "overlap": round(score, 4),
        })

    order = {"exact_text": 0, "normalized_text": 1, "lexical": 2}
    candidates.sort(key=lambda row: (order[row["match"]], -row["overlap"], row["id"]))
    return {
        "candidates": candidates,
        "historical_quote": historical,
        "no_match_review": not any(row["match"] == "exact_text" and not row["risk"] for row in candidates),
        "creation_requires_confirmation": True,
    }
