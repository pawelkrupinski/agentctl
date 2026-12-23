# agentctl, part `batchtick`: one tick of the repository's batch: the open batch's plan, its assembly in a check tree, and the states it acts on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.landhold import land_hold
from agentctl.changekind import facts_tick
from agentctl.redgatereds import gate_reds
from agentctl.batchmembers import backlog_reconcile
from agentctl.batchplan import batch_plan
from agentctl.batchplan import batch_work
from agentctl.batchstate import batch_state_step
from agentctl.batchwaiting import waiting_after_release
from agentctl.holdforgreen import lap_holding_changes
from agentctl.ports import InboxSink, LeaseSet, RunsReader, TimeSource


def tick_batch(repo: str, d: str, clock: TimeSource, st: Any, *, identity_known: dict[Any, Any], kept_known: dict[Any, Any],
               missing_row_said: set[str], overlap_known: dict[Any, Any], production: dict[str, bool], runs: RunsReader,
               tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> list[str]:
    """One tick of the repository's batch. Returns what it did. A queue that stops moving is named by queuestall. A
    backlog batch's members are brought in line with it (backlog_reconcile), then the batch's step. st: the tick's store,
    on the tick's clock (the step and the push read the time on it)."""
    with facts_tick(tick_facts):  # the queue facts read once for the tick (changekind.py)
        done: list[str] = backlog_reconcile(d, st)
        t = st.clock()
        it, work = batch_work(st, d)
        if not work:
            return done
        if land_hold(st, t):  # the store's hold: honoured wherever `land hold` ran
            return done + ["held"]
        reds = gate_reds(repo, missing_row_said=missing_row_said, runs=runs, now=t)
        done += lap_holding_changes(st, bool(reds), t)  # a hold for green spends none of a change's deadline
        waiting = waiting_after_release(repo, d, st, t, it, reds, clock=clock, identity_known=identity_known,
                                        production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
        tick, acts = batch_plan(repo, d, st, t, it, reds, waiting, clock=clock, identity_known=identity_known,
                                kept_known=kept_known, overlap_known=overlap_known, production=production, runs=runs,
                                tick_facts=tick_facts, inbox=inbox, leases=leases)
        return done + (acts if tick is None else batch_state_step(tick, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases))
