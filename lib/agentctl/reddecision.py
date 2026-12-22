# agentctl, part `reddecision`: what a fixer asks of the owner: the decide clause of its verdict, kept whole, and whether a decision is needed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redcrashoutcome import RED_CRASH_NEUTRAL, RED_CRASH_OUTCOME
from agentctl.verdict import VerdictKind, decide_clause, verdict_kind


VERDICT_MAX = 600  # chars of a fixer's or owner's verdict kept as its lease's outcome


def verdict_cut(text: str | None, n: int = VERDICT_MAX) -> str:
    """A verdict cut to n chars that keeps its `decide[...]: ...` clause (issue 20261101T082701-ab1154: a long cause
    before `; decide:` cut the decision off, and the red, whose decision is parsed from this outcome, went back to its
    owner every turn): the cause is shortened, never the decision (itself cut only past n)."""
    text = str(text or "")
    decision = decide_clause(text) if len(text) > n else None
    if not decision:
        return text[:n]
    at = decision.at
    clause = "; " + text[at:]
    head = text[:at].rstrip().rstrip(";").rstrip()
    return (head[:max(0, n - len(clause) - 4)].rstrip() + " ..." + clause)[:max(n, len(clause) + 40)]


def red_decision_needed(d: dict[str, Any], h: dict[str, Any]) -> str | None:
    """The decision the owner must make on red d, whose launch h ended DIAGNOSED, or None (an implementer goes on)."""
    decision = decide_clause(h["outcome"])
    if decision:
        return decision.asked
    for p in reversed(d.get("history") or []):
        o = str(p.get("outcome") or "")
        if RED_CRASH_OUTCOME.match(o) or RED_CRASH_NEUTRAL.match(o):
            continue
        if verdict_kind(o) == VerdictKind.DIAGNOSED:
            return ("it was DIAGNOSED twice in a row and its fixers cannot fix it within the red rules: decide how it "
                    "is fixed (a design change, a known flip to accept, or the fix a fixer may make)")
        return None
    return None


