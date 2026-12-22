# agentctl, part `redfixinvariant`: WR, the invariant that a red fix never waits for green, and the one liveness line over a red gate
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import parse_time
from agentctl.redknobs import knob_red_liveness_max
from agentctl.core import SHORT
from agentctl.agewords import fmt_age
from agentctl.cistate import ci_state_load, snapshot_gate_reds
from agentctl.changekind import facts_for
from agentctl.redfixstall import red_fix_stalls
from agentctl.ports import InboxSink, ItemStore, RunsReader, TimeSource


def _red_streak_names(g: Any) -> Any:
    """The names (number, id) of one gate workflow's newest decided run and its failed streak, when that run is red."""
    d = g.get("decided") or {}
    if not d or d.get("conclusion") == "success":
        return set()
    out = {str(d.get("number")), str(d.get("databaseId"))}
    for r in g.get("runs") or []:
        if r.get("conclusion") == "success":
            break
        if r.get("conclusion") in ("failure", "timed_out"):
            out |= {str(r.get("number")), str(r.get("databaseId"))}
    return out


def snap_reds(snap: dict[str, Any] | None) -> set[str] | None:
    """The names (numbers and ids) of the gate's red runs on main in a CI snapshot: each red gate workflow's newest
    decided run and the failed runs of its streak since its last green; None when there is no snapshot (unread)."""
    if not snap:
        return None
    out = set().union(*(_red_streak_names(g) for g in snap.get("gate") or []))
    return out - {"None"}


def inv_wr(clock: TimeSource, st: ItemStore, reds: set[str] | None = None, *, runs: RunsReader, tick_facts: dict[str, Any],
           production: dict[str, bool], identity_known: dict[Any, Any], inbox: InboxSink) -> tuple[bool, str]:
    """WR: A RED FIX NEVER WAITS FOR GREEN (the owner, 2026-11-16). No open change whose KIND (changekind.py: its
    `Fixes-Red:` against the gate's reds and every red the store has open) is a gate red's fix is on `waiting`, and no
    fix of any open red -- the gate's or one outside it (08010c, 2026-11-19) -- is still unlanded WR_MAX after it was
    submitted. The queue tick HEALS first (batch.py release_red_fixes: a fix the open red names goes back to the queue);
    a violation that is left names the rule that holds the fix (`wait_rule`)."""
    now = clock.time()
    if reds is None:
        reds = snap_reds(ci_state_load(SHORT["movies"], now))
    facts = facts_for(reds or set(), st, tick_facts)
    if not reds and not facts["open"]:
        return True, "main green (or its gate unread) and no red open: no red fix to hold"
    bad = red_fix_stalls(st, now, facts, clock=clock, runs=runs, production=production,
                           identity_known=identity_known, inbox=inbox)
    if not bad:
        return True, "no red fix waits"
    return False, "a red fix waits: " + "; ".join(bad[:3]) + " -- `agentctl land status`, `agentctl ci-why`"


def red_fix_liveness(st: Any, t: float, snap: Any = None, *, clock: TimeSource, runs: RunsReader, tick_facts: dict[str, Any],
                      production: dict[str, bool], identity_known: dict[Any, Any], inbox: InboxSink) -> str | None:
    """THE LIVENESS LINE (the owner, 2026-11-25: the gate sat red for hours with its fix waiting and nothing said): ONE line
    when the gate has been red for over RED_LIVENESS_MAX while a red-fix change is not progressing -- the change and the
    exact rule blocking it (red_fix_stalls) -- else None. `agentctl status` and `red status` print it."""
    snap = ci_state_load(SHORT["movies"], t) if snap is None else snap
    rows = [g for g in snapshot_gate_reds(snap) if g.get("since")] if snap else []
    if not rows:
        return None
    age_since = t - min(parse_time(g["since"]).timestamp() for g in rows)
    if age_since <= knob_red_liveness_max():
        return None
    stalls = red_fix_stalls(st, t, facts_for(snap_reds(snap), st, tick_facts), clock=clock, runs=runs,
                            production=production, identity_known=identity_known, inbox=inbox)
    if not stalls:
        return None
    return (f"RED FIX STALLED: the gate has been red {fmt_age(age_since)}; {stalls[0]}"
            + (f" (and {len(stalls) - 1} more)" if len(stalls) > 1 else ""))


def red_fix_liveness_line(st: Any, t: float, *, clock: TimeSource, runs: RunsReader, tick_facts: dict[str, Any],
                          production: dict[str, bool], identity_known: dict[Any, Any], inbox: InboxSink) -> str | None:
    """red_fix_liveness for a status text (`status`, `red status`): None too when it cannot be read (a store down: the
    status says so itself)."""
    try:
        return red_fix_liveness(st, t, clock=clock, runs=runs, tick_facts=tick_facts, production=production,
                                identity_known=identity_known, inbox=inbox)
    except (Exception, SystemExit):
        return None
