# agentctl, part `gatecycle`: one gate publish: the gate read once, the red tick on that snapshot, the summary line, the branch reds settled and routed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.repos import slug
from agentctl.gateline import gate_skipped, publish_gate_line
from agentctl.redtickrun import red_tick_bounded
from agentctl.ciruns import CiRuns
from agentctl.machine import MachineProbe
from agentctl.clock import Clock
from agentctl.ports import InboxSink, LeaseSet, SleepSource
from agentctl.branches import settle_and_route_branch_reds
from agentctl.gatesnapshot import gate_snapshot
from agentctl.caches import MainLooks


def gate_publish_cycle(repo: str, store: Any, registry: ConditionRegistry, *, clock: Clock, runs: CiRuns, ran_at: dict[str, float],
                       flow_bounds: dict[Any, Any], retired: dict[Any, Any], missing_row_said: set[str],
                       never_green_at: dict[Any, Any], bounded: dict[str, Any], machine: MachineProbe, inbox: InboxSink,
                       blocker: dict[str, Any], link_reads: dict[Any, Any], sleeps: SleepSource, lander_landed_at: dict[Any, Any],
                       main_fetched: dict[Any, Any], trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> None:
    """One publish: the gate read once, the red tick on that snapshot, the summary line published, the branch reds
    settled and routed."""
    try:
        o_r = slug(repo)
        snap = gate_snapshot(o_r, repo, store, clock=clock, flow_bounds=flow_bounds, ran_at=ran_at, runs=runs, looks=looks)
        # THE RED TICK ON THIS SNAPSHOT before its line is published: every red it shows is an item, offered or held
        # (never NOBODY)
        red_tick_bounded(repo, store, registry, snap, clock=clock, runs=runs, ran_at=ran_at, retired=retired,
                         missing_row_said=missing_row_said, never_green_at=never_green_at, bounded=bounded, machine=machine,
                         inbox=inbox, blocker=blocker, link_reads=link_reads, sleeps=sleeps, lander_landed_at=lander_landed_at,
                         main_fetched=main_fetched, trailer_fixes=trailer_fixes, looks=looks, leases=leases)
        publish_gate_line(o_r, snap, repo, store, clock=clock, retired=retired, missing_row_said=missing_row_said,
                          never_green_at=never_green_at, runs=runs)
    except (Exception, SystemExit) as e:
        gate_skipped(e)
        return
    settle_and_route_branch_reds(o_r, snap, store, clock.time(), inbox=inbox)
