# agentctl, part `batchtick`: one tick of the repository's batch: the open batch's plan, its assembly in a check tree, and the states it acts on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.landhold import land_hold
from agentctl.context import Context
from agentctl.changekind import facts_tick
from agentctl.redgatereds import gate_reds
from agentctl.batchmembers import backlog_reconcile
from agentctl.batchplan import batch_plan
from agentctl.batchplan import batch_work
from agentctl.batchstate import batch_state_step


def tick_batch(repo: str, d: str, clock: Any, st: Any, *, ctx: Context) -> list[str]:
    """One tick of the repository's batch. Returns what it did. A queue that stops moving is named by queuestall."""
    with facts_tick(ctx.caches.tick_facts):  # the queue facts read once for the tick (changekind.py)
        return _tick_batch(repo, d, st, ctx=ctx)


def _tick_batch(repo: str, d: str, st: Any, *, ctx: Context) -> list[str]:
    """A backlog batch's members brought in line with it (backlog_reconcile), then the batch's step. st: the tick's
    store, on the tick's clock (batch_step and the push read the time on it)."""
    return backlog_reconcile(d, st) + batch_step(repo, d, st, ctx=ctx)


def batch_step(repo: str, d: str, st: Any, *, ctx: Context) -> list[str]:
    t = st.clock()
    it, work = batch_work(st, d)
    if not work:
        return []
    if land_hold(st, t):  # the store's hold: honoured wherever `land hold` ran
        return ["held"]
    reds = gate_reds(repo, missing_row_said=ctx.caches.missing_row_said, runs=ctx.runs)
    tick, acts = batch_plan(repo, d, st, t, it, reds, ctx=ctx)
    return acts if tick is None else batch_state_step(tick, ctx=ctx)


