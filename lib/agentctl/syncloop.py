# agentctl, part `syncloop`: the laptop's sync loop: its steps in order, from the groups that each own a concern
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.conditionregistry import ConditionRegistry
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.caches import StatusMemos
from agentctl.machine import MachineProbe
from agentctl.syncplumbing import SyncRole, plumbing_steps
from agentctl.syncwatches import watch_steps
from agentctl.syncupkeep import upkeep_steps
from agentctl.synclanding import landing_steps
from agentctl.syncdispatch import DispatchSteps, dispatch_steps
from agentctl.escalationnotify import notify_escalations


def sync_steps(repo: str, d: str, o_r: str, clock: Clock, store: Any,
               registry: ConditionRegistry, *, bounded: dict[str, Any], detached: list[Any], identity_known: dict[Any, Any],
               landed_looked: dict[str, float], machine: MachineProbe, production: dict[str, bool], ran_at: dict[str, float],
               regen_answered: dict[Any, Any], route_seen: dict[str, Any], runs: CiRuns, status: StatusMemos,
               tick_facts: dict[str, Any], zombies_seen: set[int]) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The laptop's loop once the store is remote: it never ticks. clock, store and registry (the conditions' probes and
    actions): the process's (cli's)."""
    role = SyncRole(store)
    holders = DispatchSteps(repo, o_r, store, clock.time, ran_at, bounded, status.blocker)
    return (("laptop role", role.claim),
            *plumbing_steps(store, clock.time, role, zombies_seen=zombies_seen, detached=detached,
                            notify=lambda: notify_escalations(store, runs=runs)),
            *landing_steps(repo, d, store, clock, role.duty, landed_looked=landed_looked,
                           regen_answered=regen_answered),
            *dispatch_steps(holders, role.duty),
            *watch_steps(store, registry, clock.time, role.duty),
            *upkeep_steps(repo, store, registry, clock, runs=runs, machine=machine, status=status, tick_facts=tick_facts,
                          production=production, identity_known=identity_known, ran_at=ran_at, bounded=bounded,
                          route_seen=route_seen))
