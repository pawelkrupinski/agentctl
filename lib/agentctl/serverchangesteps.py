# agentctl, part `serverchangesteps`: the server tick's change steps: the clone's health, the landed and stranded changes, the change tick, the land hold
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clock import Clock
from agentctl.waitingdir import logged, wlog
from agentctl.landhold import tick_land_hold
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.landedchange import close_landed_changes
from agentctl.strandedchanges import stranded_changes
from agentctl.queuepush import tick_changes
from agentctl.cloneheal import clone_health_lines


def change_steps(repo: str, d: str, clock: Clock, store: Any, registry: ConditionRegistry,
                 shared: Callable[[Callable[[], Any]], Callable[[], Any]], *, behind_said: dict[Any, Any],
                 identity_known: dict[Any, Any], kept_known: dict[Any, Any], landed_looked: dict[str, float],
                 missing_row_said: set[str], overlap_known: dict[Any, Any], policy_said: dict[Any, Any],
                 production: dict[str, bool], ran_at: dict[str, float], runs: RunsReader,
                 tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The tick's steps over the changes: the clone's health, the landed and stranded ones, the change tick, the hold."""
    return (("clone health", lambda: logged(d, clone_health_lines(repo, store, registry, ran_at, inbox=inbox), clock.time())),
            ("landed changes", shared(lambda: [wlog(d, f"tick: {x}", clock.time()) for x in close_landed_changes(
                repo, clock, store, d, looked=landed_looked)])),
            ("stranded changes", lambda: stranded_changes(repo, d, store, inbox=inbox)),
            ("change tick", shared(lambda: [wlog(d, f"tick: {x}", clock.time()) for x in tick_changes(
                repo, d, clock, store, behind_said=behind_said, identity_known=identity_known, kept_known=kept_known,
                missing_row_said=missing_row_said, overlap_known=overlap_known, policy_said=policy_said, production=production,
                runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)])),
            ("land hold", lambda: tick_land_hold(store, clock.time())))
