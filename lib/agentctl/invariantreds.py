# agentctl, part `invariantreds`: the invariants of the reds and the changes: W1 (a change lands within what its state allows), W2 (a red is held or offered), WR
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.invariantw1 import inv_w1
from agentctl.invariantinputs import InvariantInputs
from agentctl.statefile import read_record, write_json
from agentctl.clock import Clock
from agentctl.watchknobs import knob_w2_max
from agentctl.agewords import fmt_age
from agentctl.paths import state_root
from agentctl.context import Context
from agentctl.redrecord import red_what
from agentctl.redhold import inv_wr, red_unheld


def watchdog_state():
    return read_record(state_root("watchdog.json")) or {}


def inv_w2(clock: Clock, st: Any, *, ctx: Context) -> Any:
    """W2: every red has a live lease, an open offer, a fix on its way or an owner block -- for no red is that missing
    for W2_MAX (read from the store)."""
    try:
        bad = red_unheld(st, ctx=ctx)
    except Exception as e:
        return None, f"cannot read the store ({str(e)[:120]})"
    ws = watchdog_state()
    first = ws.get("w2_since")
    now_ = clock.time()
    if not bad:
        if first:
            write_json(state_root("watchdog.json"), {**ws, "w2_since": None})
        return True, "every red is held or offered"
    if not first:
        first = now_
        write_json(state_root("watchdog.json"), {**ws, "w2_since": first})
    it = bad[0]
    return now_ - first < knob_w2_max(), \
        f"{red_what(it['data'])} ({it['state']}) has no lease, offer, fix or block for {fmt_age(now_ - first)}"


# each invariant of this part is checked as fn(inputs): ONE signature for the table, its own parameters bound here
RED_INVARIANTS: dict[str, Callable[[InvariantInputs], Any]] = {
    "W1": lambda i: inv_w1(i.clock, i.store, i.ctx.caches.landed_looked),
    "WR": lambda i: inv_wr(i.clock, i.store, ctx=i.ctx), "W2": lambda i: inv_w2(i.clock, i.store, ctx=i.ctx)}
