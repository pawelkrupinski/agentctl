# agentctl, part `syncupkeep`: the laptop's upkeep steps: the maintenance passes and the red status snapshot
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.caches import StatusMemos
from agentctl.conditionregistry import ConditionRegistry
from agentctl.machine import MachineProbe
from agentctl.syncmaintenance import maintenance_steps
from agentctl.redstatus import red_status_text, write_red_status_snapshot
from agentctl.ports import CheckoutRepo, InboxSink, RunsReader, TimeSource


def upkeep_steps(repo: str, store: Any, registry: ConditionRegistry, clock: TimeSource, *, runs: RunsReader, live: CheckoutRepo | None, machine: MachineProbe,
                 status: StatusMemos, tick_facts: dict[str, Any], production: dict[str, bool], identity_known: dict[Any, Any],
                 ran_at: dict[str, float], bounded: dict[str, Any], route_seen: dict[str, Any], inbox: InboxSink) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The laptop's maintenance steps, the last of its sync loop, and the red status snapshot they write."""
    return maintenance_steps(repo, store, registry, clock.time, machine, runs=runs, live=live, ran_at=ran_at, threads=bounded, route_seen=route_seen,
                             snapshot=lambda: write_red_status_snapshot(store, now=clock.time, text_of=lambda s: red_status_text(
                                 s, clock=clock, runs=runs, machine=machine, status_memos=status,
                                 tick_facts=tick_facts, production=production, identity_known=identity_known, inbox=inbox)), inbox=inbox)
