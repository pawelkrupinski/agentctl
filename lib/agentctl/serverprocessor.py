# agentctl, part `serverprocessor`: ci-runner's processor: its loop of ticks over server_steps
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.hostsleep import keep_awake
from agentctl.machine import MachineProbe
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.ports import InboxSink, LeaseSet, SleepSource
from agentctl.processorsession import clone_shared_step, processor_session
from agentctl.processorloop import ProcessorLoop
from agentctl.tickstate import write_snapshot
from agentctl.serversteps import server_steps
from agentctl.caches import MainLooks


def server_processor(repo: str, clock: Clock, store: Any, registry: ConditionRegistry, once: bool, service: bool, *,
                     runs: CiRuns, machine: MachineProbe, tick_facts: dict[str, Any], production: dict[str, bool],
                     ran_at: dict[str, float], bounded: dict[str, Any], code_restart: dict[str, Any], step_errors: dict[str, Any],
                     zombies_seen: set[int], detached: list[Any], landed_looked: dict[str, float], behind_said: dict[Any, Any],
                     batch_said: dict[str, Any], policy_said: dict[Any, Any], identity_known: dict[Any, Any],
                     kept_known: dict[Any, Any], missing_row_said: set[str], overlap_known: dict[Any, Any],
                     blocker: dict[Any, Any], flow_bounds: dict[Any, Any], inbox: InboxSink, lander_landed_at: dict[Any, Any],
                     link_reads: dict[Any, Any], sleeps: SleepSource, main_fetched: dict[Any, Any], never_green_at: dict[Any, Any],
                     others_said: dict[Any, Any], retired: dict[Any, Any], trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> int:
    """ci-runner's processor: the change items (executors, pushes), the batch, the watches, the gate line, the red tick, the
    recovery registry (server_steps)."""
    with processor_session(repo, clock, once, service) as session:
        if session is None:
            return 0
        if service:
            keep_awake()
        steps = server_steps(repo, session.d, clone_shared_step(repo), clock, store, registry, batch_said=batch_said,
                             behind_said=behind_said, blocker=blocker, bounded=bounded, detached=detached, flow_bounds=flow_bounds,
                             identity_known=identity_known, inbox=inbox, kept_known=kept_known, lander_landed_at=lander_landed_at,
                             landed_looked=landed_looked, link_reads=link_reads, sleeps=sleeps, machine=machine, main_fetched=main_fetched,
                             missing_row_said=missing_row_said, never_green_at=never_green_at, others_said=others_said,
                             overlap_known=overlap_known, policy_said=policy_said, production=production, ran_at=ran_at,
                             retired=retired, runs=runs, tick_facts=tick_facts, trailer_fixes=trailer_fixes,
                             zombies_seen=zombies_seen, looks=looks, leases=leases)
        return ProcessorLoop(repo, session.d, clock, store, session.own, session.drop, steps, "server", once, session.argv, bounded,
                             step_errors, code_restart, write_snapshot, inbox=inbox).run()
