# agentctl, part `checkdecisions`: THE OWNER'S DECISIONS ON CHECKS -- where each decided check runs, why, and the numbers at which the decision is worth a second look
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# `analyze --type check --verdict` recommends from its numbers alone (checkverdict.recommendation). The owner has decided some
# checks against that mechanical call, and the verdict then shows his decision, not the call: `decided: before landing (owner
# 2026-12-06)`. A decided row is flagged only when its numbers cross back over the decision's own threshold ("decision may be
# stale: ..."), so a settled question does not come back every week.
#
# FAIL-FAST: a precheck step whose refusal skips every later step saves that much landing-check time per catch. Its value is
# catches x the minutes it saves; it is "drop" only when that is under its own cost (the runs' total time).

from dataclasses import dataclass
from typing import Optional

BEFORE_LANDING = "before landing"
MAIN_AFTER_LANDING = "main after landing"
KEEP = "keep"
MIN_WEEKS = 2.0   # weeks of data below which a threshold says nothing


@dataclass(frozen=True)
class Decision:
    """`placement` is where the owner wants the check; `below_per_100` flags it when catches per 100 changes fall under it with
    no escape over `MIN_WEEKS` (a check kept for what it catches that stopped catching); `above_per_100` flags it when catches
    rise to it or a silent escape appears (a check parked on Main that is catching a lot)."""
    placement: str
    date: str
    why: str
    below_per_100: Optional[float] = None
    above_per_100: Optional[float] = None


_BACK = "came back before landing: a week caught 4.2 identity, 1.3 itidentity, 2.2 itrest, 0.2 eslint per 100 changes and ~10 Main reds escaped, each holding every production landing 40-60 min"
_MAIN = "stays on Main after landing: 0.4-1.4 catches per 100 changes, each only a Main red, 0 silent escapes"
OWNER_DECISIONS: dict[str, Decision] = {
    "hook:identity": Decision(BEFORE_LANDING, "2026-12-06", _BACK, below_per_100=0.5),
    "hook:itidentity": Decision(BEFORE_LANDING, "2026-12-06", _BACK, below_per_100=0.5),
    "hook:itrest": Decision(BEFORE_LANDING, "2026-12-06", _BACK, below_per_100=0.5),
    "hook:eslint": Decision(BEFORE_LANDING, "2026-12-06", _BACK, below_per_100=0.1),
    "precheck:rules": Decision(KEEP, "2026-12-06", "the precheck's fail-fast step: a FAIL skips the gates, compile, ratchets and lints, so each catch saves a whole landing-check run", below_per_100=0.5),
    **{key: Decision(MAIN_AFTER_LANDING, "2026-12-03", _MAIN, above_per_100=3.0) for key in (
        "hook:drift", "hook:actionlint", "hook:snapshot", "hook:driftguards", "hook:identitydrift")},
}

# Landing-check seconds a refusal of a fail-fast precheck step saves: the gates, compile, ratchets and lints it skips.
# MEASURED, not guessed: the landing check's critical-path p50 was 304 s after the rest-shards split (movies ebdd6ee1b0,
# n=9, measured 2026-12-06 by the coordinator); re-measure from `agentctl analyze --type check` (the landing check's wall
# time, median over a week) when the shards change.
LANDING_CHECK_P50_S = 304.0
FAIL_FAST_SAVES_S: dict[str, float] = {"precheck:rules": LANDING_CHECK_P50_S}


def fail_fast_value_s(key: str, catches: int) -> Optional[float]:
    """Landing-check seconds the catches of a fail-fast step saved, None for a step that short-circuits nothing."""
    saves = FAIL_FAST_SAVES_S.get(key)
    return None if saves is None else catches * saves


def decided_words(decision: Decision) -> str:
    return f"decided: {decision.placement} (owner {decision.date})"


def stale_reason(decision: Decision, catches_per_100: float, escapes: int, silent_per_week: float, weeks: float) -> str:
    """Why the decision may be stale, "" while the numbers still stand behind it."""
    if weeks < MIN_WEEKS:
        return ""
    if decision.below_per_100 is not None and catches_per_100 < decision.below_per_100 and escapes == 0:
        return f"{catches_per_100:.1f} catches/100 < {decision.below_per_100:g} with 0 escapes over {weeks:.1f} weeks"
    if decision.above_per_100 is not None and (catches_per_100 >= decision.above_per_100 or silent_per_week > 0):
        return f"{catches_per_100:.1f} catches/100 (>= {decision.above_per_100:g}) or a silent escape ({silent_per_week:.2f}/wk) over {weeks:.1f} weeks"
    return ""


def decided_recommendation(key: str, catches_per_100: float, escapes: int, silent_per_week: float, weeks: float) -> Optional[str]:
    """The recommendation the owner's decision gives the row, None when none was made."""
    decision = OWNER_DECISIONS.get(key)
    if decision is None:
        return None
    stale = stale_reason(decision, catches_per_100, escapes, silent_per_week, weeks)
    return decided_words(decision) + (f"; decision may be stale: {stale}" if stale else "")
