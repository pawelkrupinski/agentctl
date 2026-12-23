# agentctl, part `redtick`: the tick's red step (the processor; ci-why never acts).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import threading
from typing import Any
from agentctl.redrepos import red_is_other
from agentctl.ask import red_owner_reminders
from agentctl.redtickstage import tick_dispatch, tick_stage, tick_standing
from agentctl.redtickobserve import tick_observation
from agentctl.redtickprelude import tick_capacity, tick_prelude
from agentctl.redtickopen import tick_open_reds
from agentctl.redtickstep import renew_and_reap, step_red
from agentctl.redenforce import red_enforce
from agentctl.redrekey import red_merge_rekeyed
from agentctl.ports import CheckRegistry, InboxSink, RedStore, RunsReader, SleepSource, Snapshot, TimeSource
from agentctl.caches import MainLooks


# -- the tick's red step (the processor; ci-why never acts)
red_lock = threading.Lock()


def red_tick(store: RedStore, o_r: str, repo: str | None, snap: Snapshot | None, now_: float | None = None, dispatch: bool = False,
             facts: dict[str, Any] | None = None, sync: bool = False, early: dict[str, Any] | None = None, *, registry: CheckRegistry,
             blocker: dict[str, Any], clock: TimeSource, inbox: InboxSink, lander_landed_at: dict[Any, Any], link_reads: dict[Any, Any],
             sleeps: SleepSource, main_fetched: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
             retired: dict[Any, Any], runs: RunsReader, trailer_fixes: dict[Any, Any], looks: MainLooks, rerunner: Any = None) -> list[str]:
    """One level-triggered pass: observe (unless the gate is unread: nothing opens or clears on an unknown; early reds
    too, redearly.py), each red one step (per item, inside try: one bad item never stops the tick), the claims renewed, the dispatcher. Returns what it
    did. registry: the process's ConditionRegistry (a block's probe re-run by its kind)."""
    t = now_ if now_ is not None else store.clock()
    # THE PRIMARY'S TICK also runs the store-wide passes (the migration, the blocks, the invariant); another watched
    # repo's tick only observes, opens and steps ITS OWN reds -- the primary's observation never clears another repo's
    # red (it is simply absent from it), nor the other way round
    primary = not red_is_other(o_r)
    obs, untracked = tick_observation(store, o_r, repo, snap, t, primary, early, clock=clock, missing_row_said=missing_row_said, never_green_at=never_green_at, runs=runs)
    acts, facts = tick_prelude(store, o_r, repo, snap, t, primary, facts, lander_landed_at=lander_landed_at, main_fetched=main_fetched, runs=runs, clock=clock, trailer_fixes=trailer_fixes, inbox=inbox)
    acts += tick_capacity(o_r, snap, t, runs=runs, rerunner=rerunner, inbox=inbox)
    active = tick_open_reds(store, o_r, repo, t, obs, acts, clock=clock, retired=retired, runs=runs, inbox=inbox)
    acts += tick_stage("merging re-keyed reds failed", lambda: red_merge_rekeyed(store, active, obs, inbox=inbox), [])
    acts += tick_standing(store, o_r, repo, t, registry, primary, snap, clock=clock, inbox=inbox, never_green_at=never_green_at, runs=runs)
    for key, it in list(active.items()):
        acts += step_red(store, o_r, repo, snap, facts, key, it, obs, untracked, t, clock=clock, inbox=inbox, link_reads=link_reads,
                         never_green_at=never_green_at, retired=retired, runs=runs, sleeps=sleeps, looks=looks)
    if primary:  # WAITING ON YOU: each red on the owner told once, then reminded (ask.py)
        acts += tick_stage("the owner's reminders failed", lambda: red_owner_reminders(store, t), [])
        acts += tick_stage("the invariant pass failed", lambda: red_enforce(store, facts, t, link_reads=link_reads, runs=runs, inbox=inbox,
                                                                                  sleeps=sleeps, looks=looks), [])
    if sync or dispatch:  # the sync's half on the same store (claims renewed; with dispatch its dispatcher): the tests'
        # one-process stand-in for the two hosts. In production the laptop's sync runs these (sync_steps)
        acts += tick_stage("renewing the claims failed", lambda: renew_and_reap(store, t, inbox=inbox), [])
    if dispatch:  # fixers run on the laptop (owner decision 8): its sync dispatches
        acts += tick_dispatch(store, o_r, repo, t, blocker, inbox=inbox)
    return acts


