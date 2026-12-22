# agentctl, part `serversteps`: the reconciler's tick on ci-runner: its steps in order, from the groups of steps
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clock import Clock
from agentctl.ciruns import CiRuns
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, LeaseSet, SleepSource
from agentctl.servergatesteps import gate_steps
from agentctl.serverreportsteps import report_steps
from agentctl.serverchangesteps import change_steps
from agentctl.serverbatchsteps import batch_steps
from agentctl.serverhousesteps import event_steps, lease_steps
from agentctl.caches import MainLooks


def server_steps(repo: str, d: str, shared: Callable[[Callable[[], Any]], Callable[[], Any]],
                 clock: Clock, store: Any, registry: ConditionRegistry, *, batch_said: dict[str, Any], behind_said: dict[Any, Any],
                 blocker: dict[str, Any], bounded: dict[str, Any], detached: list[Any], flow_bounds: dict[Any, Any],
                 identity_known: dict[Any, Any], inbox: InboxSink, kept_known: dict[Any, Any], lander_landed_at: dict[Any, Any],
                 landed_looked: dict[str, float], link_reads: dict[Any, Any], sleeps: SleepSource, machine: MachineProbe, main_fetched: dict[Any, Any],
                 missing_row_said: set[str], never_green_at: dict[Any, Any], others_said: dict[Any, Any],
                 overlap_known: dict[Any, Any], policy_said: dict[Any, Any], production: dict[str, bool],
                 ran_at: dict[str, float], retired: dict[Any, Any], runs: CiRuns, tick_facts: dict[str, Any],
                 trailer_fixes: dict[Any, Any], zombies_seen: set[int], looks: MainLooks, leases: LeaseSet) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The reconciler's tick on ci-runner (the one writer): the changes, the batch, the watches, the gate, the reds,
    the recovery registry. Never the laptop's duties (events -> inbox, the notifier, the network and tunnel watches, the
    fixers, upkeep): those are sync_steps. clock, store and registry (the conditions' probes and actions): the process's
    (cli's), every step's time, store and registry."""
    return (*change_steps(repo, d, clock, store, registry, shared, behind_said=behind_said, identity_known=identity_known,
                          kept_known=kept_known, landed_looked=landed_looked, missing_row_said=missing_row_said,
                          overlap_known=overlap_known, policy_said=policy_said, production=production, ran_at=ran_at, runs=runs,
                          tick_facts=tick_facts, inbox=inbox, leases=leases),
            *batch_steps(repo, d, shared, clock, store, batch_said=batch_said, identity_known=identity_known, kept_known=kept_known,
                         missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, ran_at=ran_at,
                         runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases),
            *lease_steps(d, clock, store, zombies_seen, detached),
            *gate_steps(repo, store, registry, clock, blocker=blocker, bounded=bounded, flow_bounds=flow_bounds, inbox=inbox,
                        lander_landed_at=lander_landed_at, link_reads=link_reads, sleeps=sleeps, machine=machine, main_fetched=main_fetched,
                        missing_row_said=missing_row_said, never_green_at=never_green_at, others_said=others_said, ran_at=ran_at,
                        retired=retired, runs=runs, trailer_fixes=trailer_fixes, looks=looks, leases=leases),
            *event_steps(repo, d, clock, store, registry, inbox=inbox, sleeps=sleeps),
            *report_steps(repo, d, shared, clock, store, inbox=inbox))
