# agentctl, part `redorphan`: the backstop that no gate red rests unworked: a fix-pending red with no live holder and no submitted fix is offered to a fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.agewords import fmt_age
from agentctl.clock import Clock
from agentctl.leases import red_block_of
from agentctl.redknobs import knob_red_orphan_after
from agentctl.redoffer import red_offer
from agentctl.redrecord import lease_is_live, red_active, red_lease, red_what


def fix_submitted(d: dict[str, Any]) -> bool:
    """A fix was submitted for THIS episode: the red's fix names a change or a commit, recorded at or after the red's own
    first failing run. A guessed "run on the way" (`way_awaited`, no entry, no sha) is no submission."""
    f = d.get("fix") or {}
    stale = f.get("at") is not None and float(f["at"]) < float(d.get("opened_at") or 0)  # an earlier episode's record
    return bool(f.get("entry") or f.get("sha")) and not stale


def red_orphaned(it: dict[str, Any], *, live_holder: bool, blocked: bool, t: float, after: float) -> bool:
    """PURE: a GATE red resting in fix-pending for over `after` s with no live holder, no owner block and no fix
    submitted in its episode -- nobody is working it and nothing is coming that will."""
    d = it["data"]
    return bool(d.get("gate") and it["state"] == "fix-pending" and not live_holder and not blocked
                and not fix_submitted(d) and t - it["entered_at"] > after)


def red_orphans(store: Any, t: float, after: float) -> list[dict[str, Any]]:
    """The open reds red_orphaned names (the store read once)."""
    return [it for it in red_active(store).values()
            if red_orphaned(it, live_holder=lease_is_live(store.get(red_lease(it["data"]["key"])), t),
                            blocked=bool(red_block_of(it, store)), t=t, after=after)]


def red_orphan_pass(store: Any, t: float) -> list[str]:
    """THE TICK'S BACKSTOP: each orphaned red is offered again with its guessed fix dropped; the dispatcher, next in the
    same tick, gives it a fixer (the owner hears only if that fails: WO below)."""
    acts: list[str] = []
    for it in red_orphans(store, t, knob_red_orphan_after()):
        with suppress(StaleVersion):
            line = (f"INVARIANT: {red_what(it['data'])}: fix-pending {fmt_age(t - it['entered_at'])} with nobody on it "
                    f"and no fix submitted: offered to a fixer")
            red_offer(store, it, line, data={"fix": None})
            acts.append(line)
    return acts


def inv_wo(clock: Clock, st: Any) -> Any:
    """WO: the backstop's own check -- a red orphaned past TWICE its bound means the dispatch itself failed."""
    t = clock.time()
    bad = red_orphans(st, t, 2 * knob_red_orphan_after())
    if not bad:
        return True, "no gate red rests in fix-pending with nobody on it"
    return False, f"{red_what(bad[0]['data'])} has been orphaned in fix-pending for {fmt_age(t - bad[0]['entered_at'])}"
