# agentctl, part `reddecision`: what a fixer asks of the owner: the decide clause of its verdict, kept whole, and whether a decision is needed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from agentctl.redcrashoutcome import RED_CRASH_NEUTRAL, RED_CRASH_OUTCOME


RED_DECIDE = re.compile(r"(?:;|^\W*(?-i:GAVE UP):.*?)\s*decide(\[[\w-]+\])?:\s*(.+)$", re.S | re.I)


VERDICT_MAX = 600  # chars of a fixer's or owner's verdict kept as its lease's outcome


def verdict_cut(text, n=VERDICT_MAX):
    """A verdict cut to n chars that keeps its `decide[...]: ...` clause (issue 20261101T082701-ab1154: a long cause
    before `; decide:` cut the decision off, and the red, whose decision is parsed from this outcome, went back to its
    owner every turn): the cause is shortened, never the decision (itself cut only past n)."""
    text = str(text or "")
    m = RED_DECIDE.search(text) if len(text) > n else None
    if not m:
        return text[:n]
    at = text.lower().rfind("decide", 0, m.start(2))  # RED_DECIDE ignores case: `Decide[...]:` is a clause too
    clause = "; " + text[at:]
    head = text[:at].rstrip().rstrip(";").rstrip()
    return (head[:max(0, n - len(clause) - 4)].rstrip() + " ..." + clause)[:max(n, len(clause) + 40)]


def red_decision_needed(d, h):
    """The decision the owner must make on red d, whose launch h ended DIAGNOSED, or None (an implementer goes on)."""
    m = RED_DECIDE.search(str(h["outcome"]))
    if m:
        return (m.group(1) or "") + m.group(2).strip()
    for p in reversed(d.get("history") or []):
        o = str(p.get("outcome") or "")
        if RED_CRASH_OUTCOME.match(o) or RED_CRASH_NEUTRAL.match(o):
            continue
        if re.match(r"\W*DIAGNOSED:", o):
            return ("it was DIAGNOSED twice in a row and its fixers cannot fix it within the red rules: decide how it "
                    "is fixed (a design change, a known flip to accept, or the fix a fixer may make)")
        return None
    return None


