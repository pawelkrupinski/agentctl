# agentctl, part `exceptionitems`: the exception review's store items -- the `exception-review` and `rework` machines, their names and bounds -- and the two probes that close its conditions
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# exceptionreview.py opens and moves them, exceptionverdict.py answers them; the condition registry (cliprobesstore.py)
# binds the store into the probes: an EXCEPTION_REVIEW condition closes once its review has every verdict, an
# EXCEPTION_REWORK condition once its rework is closed.

from typing import Any

from agentctl.answer import CannotTell
from agentctl.statemachines import IllegalTransition, MACHINES, StaleVersion, StateSpec, TerminalState, archived_ends
from agentctl.exceptionescapes import undecided

REVIEW, REWORK_ITEM = "exception-review", "rework"
REVIEW_OPEN, REVIEW_DONE = ("pending", "reviewing"), ("decided", "expired")
REWORK_OPEN = ("open", "taken", "fixing")
REVIEW_MAX = 24 * 3600        # s a review waits for a slot, or for its verdicts, before it expires
REWORK_ACK_MAX = 6 * 3600     # s a sent-back commit waits for its lander before a fixer takes it
REWORK_TAKEN_MAX = 24 * 3600  # s a lander that took it back (`rework ack --rework`) has before a fixer takes it
REWORK_FIX_MAX = 2 * 86400    # s a fixer's rework stays open before it expires (the escalation told the owner meanwhile)
EXCEPTION_SCAN = "exception_scan:movies"
REVIEW_CONDITION_KEY = "exception-review-"   # + the slot

MACHINES[REVIEW] = {
    "pending": StateSpec(REVIEW_MAX, "expired", ("reviewing", "expired")),
    "reviewing": StateSpec(REVIEW_MAX, "expired", ("reviewing", "decided", "expired")),
    **archived_ends("decided", "expired"),
}
MACHINES[REWORK_ITEM] = {
    "open": StateSpec(REWORK_ACK_MAX, "fixing", ("open", "taken", "acked", "reworked", "fixing")),
    "taken": StateSpec(REWORK_TAKEN_MAX, "fixing", ("acked", "reworked", "fixing")),
    "fixing": StateSpec(REWORK_FIX_MAX, "expired", ("acked", "reworked", "expired")),
    **archived_ends("acked", "reworked", "expired"),
}
MOVES = (StaleVersion, TerminalState, IllegalTransition)


def probe_exception_reviewed(a: dict[str, Any], store: Any) -> tuple[bool, str]:
    """Review a['review'] has a verdict on every case (or expired): its EXCEPTION_REVIEW condition closes."""
    it = store.item(REVIEW, a["review"])
    if not it:
        raise CannotTell(f"no review {a['review']}")
    left = undecided((it.get("data") or {}).get("cases") or [])
    return it["state"] in REVIEW_DONE, f"review {it['id']}: {it['state']}, {len(left)} commit(s) without a verdict"


def probe_exception_reworked(a: dict[str, Any], store: Any) -> tuple[bool, str]:
    """Rework a['rework'] is closed (re-landed with `Rework-Of:`, acknowledged, or expired)."""
    it = store.item(REWORK_ITEM, a["rework"])
    if not it:
        raise CannotTell(f"no rework {a['rework']}")
    return it["state"] not in REWORK_OPEN, f"rework {it['id']}: {it['state']}"
