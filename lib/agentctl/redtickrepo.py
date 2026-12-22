# agentctl, part `redtickrepo`: one repo's red tick under the red lock: the local recheck, the tick on its gate snapshot, its acts said
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import print_error
from agentctl.repos import gated_repo, slug
from agentctl.ports import CheckRegistry, InboxSink, LeaseSet, RedStore, RunsReader, SleepSource, Snapshot, TimeSource, GovernedMachine
from agentctl.cistate import ci_state_load
from agentctl.localrecheck import recheck_local
from agentctl.redtick import red_lock, red_tick
from agentctl.caches import MainLooks


def red_tick_repo(repo: str, store: RedStore, registry: CheckRegistry, snap: Snapshot | None = None, dispatch: bool = False, *,
                  blocker: dict[str, Any], bounded: dict[str, Any], clock: TimeSource, inbox: InboxSink,
                  lander_landed_at: dict[Any, Any], link_reads: dict[Any, Any], sleeps: SleepSource, machine: GovernedMachine,
                  main_fetched: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
                  ran_at: dict[str, float], retired: dict[Any, Any], runs: RunsReader, trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> list[str]:
    o_r = slug(repo)
    if not gated_repo(o_r):
        return []
    with red_lock:
        now = clock.time()
        ran_at["red tick"] = now
        recheck_local(repo, wait=False, machine=machine, threads=bounded, inbox=inbox, leases=leases, clock=clock)

        acts = red_tick(store, o_r, repo, snap or ci_state_load(o_r, now), dispatch=dispatch, registry=registry, blocker=blocker, clock=clock,
                       inbox=inbox, lander_landed_at=lander_landed_at, link_reads=link_reads, sleeps=sleeps, main_fetched=main_fetched,
                       missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs,
                       trailer_fixes=trailer_fixes, looks=looks)
    for line in acts:
        print_error(f"red: {line}")
    return acts
