# agentctl, part `queuepush`: pushing a checked change: the oldest verification first, a red fix's verification kept.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import time
from functools import partial
from typing import Any
from agentctl.ports import RunsReader
from agentctl.changekind import classify_change, classify_queue, facts_tick
from agentctl.queuepushstep import _push_checked
from agentctl.queuechangewaits import queued_waiting_on_changes
from agentctl.batchselect import batch_holds
from agentctl.queuekinds import classified_queue
from agentctl.queuechangepass import ChangePass


def tick_changes(repo: str, d: str, clock: Any, st: Any, *, behind_said: dict[Any, Any], identity_known: dict[Any, Any],
                 kept_known: dict[Any, Any], missing_row_said: set[str], overlap_known: dict[Any, Any], policy_said: dict[Any, Any],
                 production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any]) -> list[str]:
    """One tick over the change items: re-queueing re-derived (only the newest entry per worktree and branch runs), an
    executor started for each queued or lease-less checking change (red fixes first, while a slot is free), a
    checking change past its deadline back to queued (infra), a queued one past its deadline escalated, and each
    checked change pushed. Returns what it did. The queue facts are read once for the tick (changekind.py facts_tick)."""
    with facts_tick(tick_facts):
        t = clock.time()
        queue = classified_queue(repo, d, st, t, clock=clock, identity_known=identity_known, missing_row_said=missing_row_said,
                                 production=production, runs=runs, tick_facts=tick_facts)
        reds, facts, kinds, todo, did = queue.reds, queue.facts, queue.kinds, queue.todo, queue.did
        # PUSHES FIRST, THEN THE HOLDS (queue simulator, 2026-11-18): the holds below were read before this tick's pushes,
        # and a checked change's push due holds every backlog batch back (backlog_candidates) -- so the tree a finished
        # check had just freed went to the oldest lone check, never to the batch: under load (every tree busy, a tree
        # freed only by a check ending) no backlog batch ever formed (seed 0 of the simulator's load profile: 40 changes,
        # 40 lone checks, 0 batches). The checked changes are pushed in a first pass; the holds are read again for the
        # second, which starts checks.
        push_checked = partial(_push_checked, behind_said=behind_said, missing_row_said=missing_row_said, production=production,
                               runs=runs, tick_facts=tick_facts)
        queued_waiting = partial(queued_waiting_on_changes, behind_said=behind_said, clock=clock, identity_known=identity_known,
                                 missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs,
                                 tick_facts=tick_facts)
        classify = partial(classify_change, clock=clock, identity_known=identity_known, production=production, runs=runs)
        for phase in ("push", "check"):
            held, pheld = batch_holds(repo, d, reds, st, t, facts, clock=clock, runs=runs, identity_known=identity_known,
                                      kept_known=kept_known, missing_row_said=missing_row_said, overlap_known=overlap_known,
                                      production=production, tick_facts=tick_facts)
            # THE BATCH KEEPS ITS AGE-ORDER PLACE (review 2026-11-18): this tick runs before the batch tick, and the
            # changes held for a backlog or push batch take no tree, so a tree freed went to the next YOUNGER lone change
            # and the batch tick found none: with a steady stream of lone changes (identity changes, --no-batch) the batch
            # never formed. A lone change younger than the oldest held one never takes the LAST free tree: that is the
            # batch's (a red fix excepted).
            batch_seq = min((x["seq"] for x in todo if x["id"] in held | pheld), default=None)
            did += ChangePass(repo, d, st, clock, t, facts, kinds, phase, todo, held, pheld, batch_seq, queue.stacks,
                              push_checked=push_checked, queued_waiting=queued_waiting, classify=classify,
                              behind_said=behind_said, overlap_known=overlap_known, policy_said=policy_said).entries(queue.newest)
        return did
