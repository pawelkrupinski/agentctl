# agentctl, part `syncloop`: the laptop's sync loop: its steps in order, from the groups that each own a concern
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.conditionregistry import ConditionRegistry
from agentctl.caches import StatusMemos
from agentctl.machine import MachineProbe
from agentctl.laptoprole import SyncRole
from agentctl.syncplumbing import plumbing_steps
from agentctl.syncwatches import watch_steps
from agentctl.syncupkeep import upkeep_steps
from agentctl.synclanding import landing_steps
from agentctl.syncdispatch import DispatchSteps, dispatch_steps
from agentctl.escalationnotify import notify_escalations
from agentctl.ports import AgentGovernor, CheckoutRepo, InboxSink, LeaseSet, RunsReader, TimeSource


def sync_steps(repo: str, d: str, o_r: str, clock: TimeSource, store: Any,
               registry: ConditionRegistry, *, bounded: dict[str, Any], detached: list[Any], identity_known: dict[Any, Any],
               landed_looked: dict[str, float], governor: AgentGovernor, machine: MachineProbe, production: dict[str, bool], ran_at: dict[str, float],
               regen_answered: dict[Any, Any], route_seen: dict[str, Any], runs: RunsReader, live: CheckoutRepo | None = None, status: StatusMemos,
               tick_facts: dict[str, Any], zombies_seen: set[int], inbox: InboxSink, leases: LeaseSet) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The laptop's loop once the store is remote: it never ticks. clock, store and registry (the conditions' probes and
    actions): the process's (cli's)."""
    role = SyncRole(store, inbox=inbox)
    holders = DispatchSteps(repo, o_r, store, clock.time, ran_at, bounded, status.blocker, governor=governor, inbox=inbox)
    return (("laptop role", role.claim),
            *plumbing_steps(store, clock.time, role, zombies_seen=zombies_seen, detached=detached,
                            notify=lambda: notify_escalations(store, runs=runs)),
            *landing_steps(repo, d, store, clock, role.duty, landed_looked=landed_looked,
                           regen_answered=regen_answered, inbox=inbox, leases=leases),
            *dispatch_steps(holders, role.duty),
            *watch_steps(store, registry, clock.time, role.duty, inbox=inbox),
            *upkeep_steps(repo, store, registry, clock, runs=runs, live=live, machine=machine, status=status, tick_facts=tick_facts,
                          production=production, identity_known=identity_known, ran_at=ran_at, bounded=bounded,
                          route_seen=route_seen, inbox=inbox))
