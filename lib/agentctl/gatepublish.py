# agentctl, part `gatepublish`: when the gate line is published: at most every GATE_PUBLISH_INTERVAL s, at once after a push to main
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.clock import Clock, wall_epoch
from agentctl.ciruns import CiRuns
from agentctl.conditionregistry import ConditionRegistry
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, ItemStore, LeaseSet, SleepSource
from agentctl.tickknobs import knob_gate_publish, knob_step_bound
from agentctl.core import attempt, print_error, run_bounded
from agentctl.gating import gate_dirty_path
from agentctl.gatesummary import last_gate_publish
from agentctl.gatecycle import gate_publish_cycle
from agentctl.caches import MainLooks


def maybe_publish_gate(repo: str, store: ItemStore, registry: ConditionRegistry, *, clock: Clock, runs: CiRuns,
                       machine: MachineProbe, inbox: InboxSink, bounded: dict[str, Any], blocker: dict[str, Any],
                       ran_at: dict[str, float], missing_row_said: set[str], flow_bounds: dict[Any, Any],
                       retired: dict[Any, Any], never_green_at: dict[Any, Any], link_reads: dict[Any, Any], sleeps: SleepSource,
                       lander_landed_at: dict[Any, Any], main_fetched: dict[Any, Any], trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> None:
    """The processor's loop, at most every GATE_PUBLISH_INTERVAL s: read the gate (it holds the token) and publish the
    summary line for the status line. Never fatal; a failed read leaves the old file to age out (fail-closed)."""
    # a push to main since the last publish (mark_gate_dirty): publish now, not at the 45 s mark
    marked = attempt(lambda: os.path.getmtime(gate_dirty_path()) > last_gate_publish[0], False, catch=(OSError,))
    if not marked and wall_epoch() - last_gate_publish[0] < knob_gate_publish():
        return
    last_gate_publish[0] = wall_epoch()  # the wall's: it is compared with a file's mtime above

    if not run_bounded("gate-publish", lambda: gate_publish_cycle(
            repo, store, registry, clock=clock, runs=runs, ran_at=ran_at, flow_bounds=flow_bounds, retired=retired,
            missing_row_said=missing_row_said, never_green_at=never_green_at, bounded=bounded, machine=machine, inbox=inbox,
            blocker=blocker, link_reads=link_reads, sleeps=sleeps, lander_landed_at=lander_landed_at, main_fetched=main_fetched,
            trailer_fixes=trailer_fixes, looks=looks, leases=leases), knob_step_bound(), bounded):

        print_error("gate summary: still reading from an earlier cycle (the loop goes on)")
