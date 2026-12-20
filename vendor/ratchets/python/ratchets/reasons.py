"""THE EXCEPTION TABLES' LEAF. When an exemption's why is no SPECIFIC reason (coupling_ratchet.py, AN AGENT'S ROW ADDED; the
exemption table's header): it leads with the class's role, says 40+ characters and 6+ words besides the class's name, and no
generic phrase -- every exception table's lint (exemptions.py). And an exception table's rows
(`<kind><TAB><key><TAB><added><TAB><why><TAB><limit>`) against a measure: each kept key held to its row's LIMIT, the value it
measured when kept (limit_verdict; the ratchet engine's Spec.exceptions, baseline_ratchet.py, and exemptions.refusals)."""
from __future__ import annotations

import re
from typing import Callable, Dict, List, Mapping, Optional, Set, Tuple

REASON_MIN_CHARS, REASON_MIN_WORDS, ROLE_MAX_WORDS = 40, 6, 5
# What says nothing of the class (the owner, 2026-11-19: "not a generic 'complex' or 'needed'"): each a pattern over the
# lowercased why, and the phrase to name.
GENERIC_REASONS = (
    (r"\bcomplex(ity)?\b", "complex"),
    (r"(^|\b(is|are|it's|they're|all|were|was|be)\s+)(needed|necessary|required)\b", "needed"),
    (r"\bfor now\b", "for now"),
    (r"\btodo\b", "TODO"),
    (r"\btemporar(y|ily)\b", "temporary"),
    (r"\b(fix|split|cut|clean|refactor)\w*\s+(\w+\s+)?later\b", "later"),
    (r"\bhard to (split|cut|refactor|break)\b", "hard to split"),
    (r"\b(can'?t|cannot|could not) be (split|cut)\b", "cannot be split"),
    (r"\btoo (many|big|large)\b", "too many"),
    (r"\blegacy\b", "legacy"),
    (r"\b(big|large|god) class\b", "big class"),
    (r"\buses (a lot|lots|many things)\b", "uses a lot"),
)
EXEMPT_TRAILER = re.compile(r"exempt\s+(\S+)\s*(?:—|–|--|-|:)\s*(.*)$")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}$")
REASON_SHAPE = ("`<role>: <what it does, and why it needs these collaborators>`, e.g. `pipeline stage: clusters a family's"
                " members; needs the evidence, edges and solver it sequences`")


def key_names(key: str) -> Set[str]:
    """The names a key spells, none of which counts towards its why's size: the key whole, its last `:`/`/`/`|` segment
    and that segment's last `.` part (THE WHY LINT'S UNION: one table stripped the whole key and its last segment over
    `[:/.|]`, the other the last path segment and its last `.` part; stripping every one of them is the stricter)."""
    segment = re.split(r"[:/|]", key)[-1]
    return {n for n in (key, segment, segment.rsplit(".", 1)[-1], re.split(r"[:/.|]", key)[-1]) if n}


def reason_problems(pattern: str, why: str) -> List[str]:
    """Why `why` is no SPECIFIC reason for exempting `pattern` (AN AGENT'S ROW ADDED, the exemption table's header): it
    leads with the class's role, says 40+ characters and 6+ words besides the class's name, and no generic phrase."""
    text = why.strip()
    out: List[str] = []
    role, sep, _ = text.partition(":")
    if not sep or not role.strip() or len(role.split()) > ROLE_MAX_WORDS:
        out.append(f"lead with the class's role: {REASON_SHAPE}")
    rest = text
    for name in sorted(key_names(pattern), key=len, reverse=True):
        rest = rest.replace(name, " ")
    if not re.sub(r"[\W_]+", "", rest):
        out.append("the class's name is the whole reason")
    elif len(rest.strip()) < REASON_MIN_CHARS or len(rest.split()) < REASON_MIN_WORDS:
        out.append(f"too short: {REASON_MIN_CHARS}+ characters and {REASON_MIN_WORDS}+ words besides the class's name")
    lowered = text.lower()
    out += [f"`{phrase}` is generic: say what the class does and which collaborators it needs for it"
            for rx, phrase in GENERIC_REASONS if re.search(rx, lowered)]
    return out


def table_limits(text: str) -> Dict[Tuple[str, str], Optional[float]]:
    """An exception table's rows (`#` lines skipped): each key's limit, its fifth column, None for a row with no number there."""
    out: Dict[Tuple[str, str], Optional[float]] = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            cells = (line.split("\t") + [""] * 5)[:5]
            try:
                out[(cells[0], cells[1])] = float(cells[4])
            except ValueError:
                out[(cells[0], cells[1])] = None
    return out


def limit_verdict(limit: Optional[float], value: Optional[float]) -> str:
    """Why one excepted key's measure is refused against its row's limit ("" when it is at it)."""
    if limit is None:
        return f"no `limit` column (the value it measured when exempted{'' if value is None else f': {value:g}'})"
    if value is None:
        return "within its rule now (or gone): strike its exemption"
    if value > limit:
        return f"{value:g}, past its exemption's limit {limit:g} -- cut it back, or raise the limit with the kind's trailer"
    if value < limit:
        return f"fell to {value:g}, below its exemption's limit {limit:g} -- lower the limit to it (every fall is recorded)"
    return ""


def kept_split(current: Mapping[Tuple[str, str], float], table: str,
               judged: Callable[[str, str], bool]) -> Tuple[Dict[Tuple[str, str], float], List[str]]:
    """(`current` without the keys the exception table's `table` text keeps, each kept key's limit refusal), over the rows
    `judged(kind, key)`: a key kept on purpose never reaches a baseline and is held to its row's limit instead."""
    kept = {k: limit for k, limit in table_limits(table).items() if judged(*k)}
    verdicts = [(kind, key, limit_verdict(limit, current.get((kind, key)))) for (kind, key), limit in sorted(kept.items())]
    return {k: v for k, v in current.items() if k not in kept}, [f"{kind} {key}: {v}" for kind, key, v in verdicts if v]
