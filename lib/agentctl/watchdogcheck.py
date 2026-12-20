# agentctl, part `watchdogcheck`: `agentctl watchdog`'s check of one invariant: probed, printed, its condition opened or closed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.answer import Answer
from agentctl.conditionregistry import ConditionRegistry
from agentctl.invariantinputs import InvariantInputs
from agentctl.conditions import close_condition, open_conditions, run_probe
from agentctl.invariants import probe_invariant
from agentctl.watchdogkick import kick_silent_processor
from agentctl.watchdogtell import report_violation
from agentctl.store import StoreUnavailable


def check_invariant(wid: Any, st: Any, misses: Any, woke: Any, registry: ConditionRegistry, inputs: InvariantInputs) -> Any:
    """One invariant probed and printed: a violation counted and told, a restored one's condition closed, a silent
    processor kicked (W5). True when it is violated."""
    clock, store = inputs.clock, inputs.store
    r = run_probe(partial(probe_invariant, inputs=inputs), {"id": wid})
    key = f"invariant-{wid}"
    try:
        cond = next((c for c in open_conditions(store) if c["key"] == key), None)
    except StoreUnavailable as e:  # ONE UNREADABLE STORE NEVER ABORTS THE PASS (issue 2d134b): the rest is still checked
        print(f"{wid}: {probe_word(r.ok)} -- {r.detail} (its condition unread: {str(e)[:120]})")
        return r.ok is Answer.NO
    print(f"{wid}: {probe_word(r.ok)} -- {r.detail}")
    if r.ok is Answer.NO:
        misses[wid] = int(misses.get(wid) or 0) + 1
        report_violation(wid, r, cond, st, misses[wid], clock, store, inbox=inputs.inbox)
        if wid == "W5":
            kick_silent_processor(st, woke, clock)
    elif r.ok is Answer.YES:
        misses.pop(wid, None)
        if cond:
            close_condition(cond, r, store, registry, inbox=inputs.inbox)
    return r.ok is Answer.NO


def probe_word(ok: Answer) -> str:
    return {Answer.YES: "ok", Answer.UNKNOWN: "cannot tell", Answer.NO: "VIOLATED"}[ok]
