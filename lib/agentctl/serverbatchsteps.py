# agentctl, part `serverbatchsteps`: the server tick's batch steps: the batch tick, the watches and the land refs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable, Sequence
from agentctl.clock import Clock
from agentctl.waitingdir import wlog
from agentctl.ports import RunsReader
from agentctl.queuesubmit import sweep_land_refs
from agentctl.watchtick import tick_watches
from agentctl.batch import say_batch
from agentctl.batchtick import tick_batch
from agentctl.batchselect import push_candidates
from agentctl.backlogselect import backlog_candidates


def batch_steps(repo: str, d: str, shared: Callable[[Callable[[], Any]], Callable[[], Any]], clock: Clock, store: Any,
                *, batch_said: dict[str, Any], identity_known: dict[Any, Any], kept_known: dict[Any, Any],
                missing_row_said: set[str], overlap_known: dict[Any, Any], production: dict[str, bool], ran_at: dict[str, float],
                runs: RunsReader, tick_facts: dict[str, Any]) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The tick's steps over the batch and what follows a push: the batch tick, the watches, the land refs."""
    return (("batch tick", shared(lambda: say_batch(d, tick_batch(
        repo, d, clock, store, identity_known=identity_known, missing_row_said=missing_row_said, production=production,
        runs=runs, tick_facts=tick_facts,
        push_candidates=partial(push_candidates, clock=clock, identity_known=identity_known, kept_known=kept_known,
                                missing_row_said=missing_row_said, overlap_known=overlap_known, production=production,
                                runs=runs, tick_facts=tick_facts),
        backlog_candidates=partial(backlog_candidates, clock=clock, identity_known=identity_known,
                                   missing_row_said=missing_row_said, overlap_known=overlap_known, production=production,
                                   runs=runs, tick_facts=tick_facts)), batch_said))),
            ("watches", lambda: [wlog(d, f"tick: {x}") for x in tick_watches(clock, store, runs=runs)]),
            ("land refs", shared(lambda: [wlog(d, f"tick: {x}") for x in sweep_land_refs(repo, d, store, ran_at)])))
