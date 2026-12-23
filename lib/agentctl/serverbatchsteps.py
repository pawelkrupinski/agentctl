# agentctl, part `serverbatchsteps`: the server tick's batch steps: the batch tick, the watches and the land refs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.clock import Clock
from agentctl.waitingdir import wlog
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.queuesubmit import sweep_land_refs
from agentctl.watchtick import tick_watches
from agentctl.batch import say_batch
from agentctl.batchtick import tick_batch


def batch_steps(repo: str, d: str, shared: Callable[[Callable[[], Any]], Callable[[], Any]], clock: Clock, store: Any,
                *, runs: RunsReader, tick_facts: dict[str, Any], production: dict[str, bool], missing_row_said: set[str],
                identity_known: dict[Any, Any], kept_known: dict[Any, Any], overlap_known: dict[Any, Any], batch_said: dict[str, Any],
                ran_at: dict[str, float], inbox: InboxSink, leases: LeaseSet) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The tick's steps over the batch and what follows a push: the batch tick, the watches, the land refs."""
    return (("batch tick", shared(lambda: say_batch(d, tick_batch(
        repo, d, clock, store, identity_known=identity_known, kept_known=kept_known, missing_row_said=missing_row_said,
        overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases), batch_said, clock.time()))),
            ("watches", lambda: [wlog(d, f"tick: {x}", clock.time()) for x in tick_watches(clock, store, runs=runs)]),
            ("land refs", shared(lambda: [wlog(d, f"tick: {x}", clock.time()) for x in sweep_land_refs(repo, d, store, ran_at, clock.time())])))
