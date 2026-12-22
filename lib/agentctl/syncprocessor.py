# agentctl, part `syncprocessor`: the laptop's processor: its loop of ticks over sync_steps, and the read-only status page beside it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.caches import StatusMemos
from agentctl.conditionregistry import ConditionRegistry
from agentctl.hostsleep import keep_awake
from agentctl.machine import MachineProbe
from agentctl.processorsession import processor_session
from agentctl.processorloop import ProcessorLoop
from agentctl.tickstate import write_snapshot
from agentctl.syncloop import sync_steps
from agentctl.statusserve import status_page_start
from agentctl.ports import AgentGovernor, CheckoutRepo, InboxSink, LeaseSet, RunsReader, TimeSource


def sync_processor(repo: str, clock: TimeSource, store: Any, registry: ConditionRegistry, once: bool, service: bool, *,
                   governor: AgentGovernor, runs: RunsReader, live: CheckoutRepo | None = None, machine: MachineProbe, status: StatusMemos, status_page: dict[str, Any],
                   tick_facts: dict[str, Any], production: dict[str, bool], identity_known: dict[Any, Any],
                   ran_at: dict[str, float], bounded: dict[str, Any], code_restart: dict[str, Any], step_errors: dict[str, Any],
                   detached: list[Any], zombies_seen: set[int], landed_looked: dict[str, float], regen_answered: dict[Any, Any],
                   route_seen: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> int:
    """The laptop's processor: the outbox, the state mirror, events -> inbox and the notifier, claims, the fixer dispatcher,
    the network and tunnel watches, upkeep (sync_steps); the read-only status page beside them when it is the service."""
    with processor_session(repo, clock, once, service) as session:
        if session is None:
            return 0
        if service:
            keep_awake()  # a plugged-in laptop never sleeps under the service (no-op off macOS)
            status_page_start(machine, status_page, status, clock)  # a daemon thread (see "the status page"); never fatal
        steps = sync_steps(repo, session.d, session.o_r, clock, store, registry, bounded=bounded, detached=detached,
                           identity_known=identity_known, landed_looked=landed_looked, governor=governor, machine=machine, production=production,
                           ran_at=ran_at, regen_answered=regen_answered, route_seen=route_seen, runs=runs, live=live, status=status,
                           tick_facts=tick_facts, zombies_seen=zombies_seen, inbox=inbox, leases=leases)
        return ProcessorLoop(repo, session.d, clock, store, session.own, session.drop, steps, "sync", once, session.argv, bounded,
                             step_errors, code_restart, write_snapshot, inbox=inbox).run()
