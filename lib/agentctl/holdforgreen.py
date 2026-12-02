# agentctl, part `holdforgreen`: a production change CHECKED, HOLDING FOR GREEN while main's gate is red: pre-checked on
# what it will be pushed onto (main plus the gate's fix), its deadline kept while only the gate holds it, its label
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any, NamedTuple
from agentctl.statemachines import HOLDING_LABEL, StaleVersion, machine_state
from agentctl.core import git, remote
from agentctl.ports import InboxSink, RunsReader
from agentctl.redfixes import commit_fixes
from agentctl.redland import gate_red_names, may_land_on_red
from agentctl.changekind import facts_for
from agentctl.waitingdir import ChangeRecords


# CHECKED, HOLDING FOR GREEN (the owner, 2026-12-02: "do it"; batch #166 of that morning). A production change the red
# gate refuses is checked anyway -- alone, then with the others holding as ONE tree (the waiting batch's red pre-check,
# batchprecheck.py) -- and holds, `checked, holding for green` (its item's state is still `waiting`). Three faults made
# the hold cost a round at green:
#  - ITS PRE-CHECK WAS OF THE WRONG TREE. It ran on main as it was, and the gate's fix landed after it: at green main
#    was main plus the fix, read by its checks, so #166 checked its one change again (15 min, then 8 more when main
#    moved during that), and five changes checked meanwhile waited behind it. Now the pre-check is of what the changes
#    will be pushed onto: while a fix of the gate red is in flight (checking, checked or pushing) the pre-check waits
#    for it, and once a commit naming the gate red lands on main it runs again on that main. At green main is the tree
#    the batch was checked on, its verdict kept (batchrounds.green_batch_depth), and every holding change lands in ONE
#    push at once. Main moving otherwise while red is still judged once, at green (MINIMAL RECHECKS, then one fast
#    check of them all together).
#  - ITS DEADLINE RAN OUT FOR THE GATE'S SAKE. The `waiting` state's 6 h ran from when it began holding; a long red
#    spent it, though holding for green is no fault of the change. While the gate is red each holding change's
#    deadline is kept HOLD_LAP_MARGIN or more ahead (a quiet lap, `held_for_green` the time it began), and at green it
#    starts afresh from the green (holding_laps).
#  - ITS NAME. `waiting` read as unchecked: `land status` and the status line say `checked, holding for green`
#    (statemachines.STATE_LABELS).
GATE_FIX_IN_FLIGHT = ("checking", "checked", "pushing")  # a fix whose check or push is under way: it lands by itself
HOLD_LAP_MARGIN = 3600  # s: a holding change's deadline is lapped once it is nearer than this while the gate is red


def gate_fix_in_flight(repo: str, d: str, st: Any, reds: Any, *, production: dict[str, bool], runs: RunsReader,
                       tick_facts: dict[str, Any], inbox: InboxSink) -> dict[str, Any] | None:
    """The oldest change of the queue in flight (GATE_FIX_IN_FLIGHT) that is a fix of the gate red and may land on it
    -- what the holding changes will be pushed onto --, else None."""
    if not reds:
        return None
    facts = facts_for(reds, st, tick_facts)
    for e in ChangeRecords(st, d).queued():  # in seq order
        if e.get("status") in GATE_FIX_IN_FLIGHT and may_land_on_red(
                facts, e, repo, store=st, production=production, runs=runs, inbox=inbox).gate_fix:
            return e
    return None


def gate_fix_landed_since(repo: str, st: Any, base: str | None, reds: Any, *, runs: RunsReader,
                          tick_facts: dict[str, Any], inbox: InboxSink) -> str | None:
    """The first commit on main since base whose counting `Fixes-Red:` names the gate red (a pre-check on base is of
    the wrong tree: the holding changes will be pushed onto that fix), else None."""
    main = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
    if not base or not main or base == main or not reds:
        return None
    names = gate_red_names(facts_for(reds, st, tick_facts))
    for c in git(repo, "rev-list", "--reverse", f"{base}..{main}", check=False).stdout.split():
        if commit_fixes(repo, c, st, runs=runs, inbox=inbox) & names:
            return c
    return None


class HoldLap(NamedTuple):
    """One holding change's deadline restarted: its item, the `held_for_green` it is left with, and what is said."""
    it: dict[str, Any]
    held: float | None
    text: str


def holding_laps(items: list[dict[str, Any]], red: bool, t: float) -> list[HoldLap]:
    """THE HOLD'S DEADLINE (pure): while the gate is red, each `waiting` item that is not marked yet or whose deadline
    is within HOLD_LAP_MARGIN gets its deadline restarted (marked `held_for_green` from t); at green each marked one
    gets it restarted once from the green and its mark cleared."""
    return [lap for lap in (_holding_lap(it, red, t) for it in items if it.get("state") == "waiting") if lap]


def _holding_lap(it: dict[str, Any], red: bool, t: float) -> HoldLap | None:
    """holding_laps' answer for one `waiting` item."""
    held = (it.get("data") or {}).get("held_for_green")
    if red and (not held or float(it["deadline"]) - t < HOLD_LAP_MARGIN):
        return HoldLap(it, float(held or t), f"{it['id']}: {HOLDING_LABEL}: the gate is red; its deadline runs from "
                                             "the green, not from its hold")
    if not red and held:
        return HoldLap(it, None, f"{it['id']}: the gate is green: its hold for green is over, its deadline counts "
                                 "from now")
    return None


def lap_holding_changes(st: Any, red: bool, t: float) -> list[str]:
    """The batch tick's step: holding_laps over the `waiting` items, each a quiet self-move (no audience) re-deadlined
    to its state's own deadline; a stale version is the next tick's."""
    done = []
    for lap in holding_laps(st.items("change", ["waiting"]), red, t):
        with suppress(StaleVersion):
            st.transition("change", lap.it["id"], "waiting", lap.it["version"], data={"held_for_green": lap.held},
                          event={"text": lap.text, "cause": "gate-red", "severity": "info"},
                          deadline_s=machine_state("change", "waiting").deadline)
            done.append(lap.text)
    return done
