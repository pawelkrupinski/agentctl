# agentctl, part `redtickstep`: the red tick's stepping half: one red's step, the claims renewed and the orphans reaped
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.core import print_error
from agentctl.ports import InboxSink, RunsReader, SleepSource, TimeSource
from agentctl.redrecord import red_what
from agentctl.orphanreap import red_reap_orphans
from agentctl.reduntracked import red_active_untracked, red_untrack
from agentctl.redearly import early_unobserved
from agentctl.redstep import red_step
from agentctl.redheldidle import red_renew_holders
from agentctl.caches import MainLooks


def step_red(store: Any, o_r: Any, repo: Any, snap: Any, facts: Any, key: Any, it: Any, obs: Any, untracked: Any, t: Any, *, clock: TimeSource, inbox: InboxSink,
             link_reads: dict[Any, Any], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader,
             sleeps: SleepSource, looks: MainLooks) -> Any:
    """One red's step (what it did): untracked, or its run ended or cleared, then its own step. A failure is told and
    stops only this red; a version another writer moved waits for the next tick."""
    try:
        why = red_active_untracked(store, o_r, it, untracked, obs, t, ci_runs=runs, clock=clock, never_green_at=never_green_at)
        if why:
            red_untrack(store, it, why)
            return [f"untracked {red_what(it['data'])}: {why}"]
        return early_unobserved(store, it, obs, snap, repo, o_r, t, inbox=inbox) + red_step(store, it, obs, snap, facts, repo, o_r, t, clock=clock, inbox=inbox,
                                                                            link_reads=link_reads, retired=retired, runs=runs, sleeps=sleeps, looks=looks)
    except StaleVersion:
        return []  # another writer moved it: the next tick
    except (Exception, SystemExit) as e:
        print_error(f"red tick: {key}: {type(e).__name__}: {str(e)[:200]}")
        return []


def renew_and_reap(store: Any, t: Any, *, inbox: InboxSink) -> Any:
    red_renew_holders(store, t, inbox=inbox)
    return red_reap_orphans(store, t, inbox=inbox)
