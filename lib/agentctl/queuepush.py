# agentctl, part `queuepush`: pushing a checked change: the oldest verification first, a red fix's verification kept.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import time
from typing import Any
from agentctl.holdgraph import stack_map
from agentctl.waitingdir import ChangeRecords
from agentctl.queuehold import break_hold_cycles
from agentctl.context import Context
from agentctl.queuenewest import newest_entries
from agentctl.changekind import classify_queue, facts_tick
from agentctl.batchselect import push_held
from agentctl.queuekinds import classified_queue
from agentctl.queuechangepass import ChangePass
from agentctl.backlogselect import backlog_held


def tick_changes(repo: str, d: str, clock: Any, st: Any, *, ctx: Context) -> list[str]:
    """One tick over the change items (_tick_changes), the queue facts read once for it (changekind.py facts_tick)."""
    with facts_tick(ctx.caches.tick_facts):
        return _tick_changes(repo, d, clock, st, ctx=ctx)


def batch_holds(repo: str, d: str, reds: Any, st: Any, t: float, facts: Any, *, clock: Any, runs: Any,
                identity_known: dict[Any, Any], kept_known: dict[Any, Any], missing_row_said: set[str],
                overlap_known: dict[Any, Any], production: dict[str, bool], tick_facts: dict[str, Any]) -> tuple[set[str], set[str]]:
    """The ids of the queued changes held back for the next backlog batch and for the next push batch."""
    return (backlog_held(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known,
                         missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs,
                         tick_facts=tick_facts),
            push_held(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, kept_known=kept_known,
                      missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs,
                      tick_facts=tick_facts))


def _tick_changes(repo: str, d: str, clock: Any, st: Any, *, ctx: Context) -> list[str]:
    """One tick over the change items: re-queueing re-derived (only the newest entry per worktree and branch runs), an
    executor started for each queued or lease-less checking change (red fixes first, while a slot is free), a
    checking change past its deadline back to queued (infra), a queued one past its deadline escalated, and each
    checked change pushed. Returns what it did."""
    t = clock.time()
    reds, facts, kinds, todo = classified_queue(repo, d, st, t, ctx=ctx)
    runs = newest_entries(st, d, todo)
    did = break_hold_cycles(st, d, runs)  # A HOLD CYCLE IS BROKEN (holdgraph.py)
    stacks = stack_map(todo, ChangeRecords(st, d).every())  # A STACKED CHANGE WAITS FOR ITS PARENT
    # PUSHES FIRST, THEN THE HOLDS (queue simulator, 2026-11-18): the holds below were read before this tick's pushes,
    # and a checked change's push due holds every backlog batch back (backlog_candidates) -- so the tree a finished
    # check had just freed went to the oldest lone check, never to the batch: under load (every tree busy, a tree
    # freed only by a check ending) no backlog batch ever formed (seed 0 of the simulator's load profile: 40 changes,
    # 40 lone checks, 0 batches). The checked changes are pushed in a first pass; the holds are read again for the
    # second, which starts checks.
    for phase in ("push", "check"):
        held, pheld = batch_holds(repo, d, reds, st, t, facts, clock=ctx.clock, runs=ctx.runs, identity_known=ctx.caches.identity_known,
                                  kept_known=ctx.caches.kept_known, missing_row_said=ctx.caches.missing_row_said,
                                  overlap_known=ctx.caches.overlap_known, production=ctx.caches.production,
                                  tick_facts=ctx.caches.tick_facts)
        # THE BATCH KEEPS ITS AGE-ORDER PLACE (review 2026-11-18): this tick runs before the batch tick, and the
        # changes held for a backlog or push batch take no tree, so a tree freed went to the next YOUNGER lone change
        # and the batch tick found none: with a steady stream of lone changes (identity changes, --no-batch) the batch
        # never formed. A lone change younger than the oldest held one never takes the LAST free tree: that is the
        # batch's (a red fix excepted).
        batch_seq = min((x["seq"] for x in todo if x["id"] in held | pheld), default=None)
        did += _tick_changes_pass(repo, d, st, clock, t, facts, kinds, phase, runs, todo, held, pheld, batch_seq,
                                  stacks, ctx=ctx)
    return did


def _tick_changes_pass(repo, d, st, clock, t, facts, kinds, phase, mine, todo, held, pheld, batch_seq, stacks, *, ctx):
    """One pass of tick_changes over the newest entries: `push` (the checked and interrupted pushes) or `check` (the
    rest: executors started, deadlines). facts: queue_facts; kinds: each entry's kind (classify_queue); stacks: each
    stacked entry's parent (holdgraph.py stack_map)."""
    run = ChangePass(repo, d, st, clock, t, facts, kinds, phase, todo, held, pheld, batch_seq, stacks, ctx=ctx)
    did = []
    for e in mine:
        did += run.entry(e)
    return did
