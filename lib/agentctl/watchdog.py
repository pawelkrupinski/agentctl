# agentctl, part `watchdog`: `agentctl watchdog`, the cheap launchd pass over the invariants (invariants.py): their conditions, the processor kicked awake.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.conditionregistry import ConditionRegistry
from agentctl.statefile import write_json
from agentctl.paths import state_root
from agentctl.beats import write_beat
from agentctl.context import Context
from agentctl.invariants import INVARIANTS
from agentctl.invariantreds import watchdog_state
from typing import Any
from agentctl.watchdogkick import awake_since
from agentctl.watchdogunheld import print_unheld
from agentctl.watchdogcheck import check_invariant


def cmd_watchdog(a: Any, clock: Any, store: Any, registry: ConditionRegistry, *, ctx: Context) -> int:
    """One watchdog pass: every invariant checked; a violation opens its INVARIANT condition (and notifies), a restored
    one closes it; W5 kickstarts the processor. Prints one line per invariant. clock and store: cli's (the invariants'
    probe is wired with the same)."""
    st = watchdog_state()
    woke = awake_since(st, clock.time())
    write_beat("watchdog")
    misses = dict(st.get("misses") or {})
    violated = [check_invariant(wid, st, misses, woke, clock, store, registry, ctx=ctx) for wid in INVARIANTS]
    print_unheld(store, clock)
    write_json(state_root("watchdog.json"), {**watchdog_state(), "misses": misses, "awake_since": woke})
    return 1 if any(violated) else 0


