# agentctl, part `batchformed`: a batch formed from the checked or queued changes: the push batch before the backlog batch, only with a check tree free
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.batchitem import batch_move, new_batch
from agentctl.queuebatchfirst import DEEP_BATCHES, check_tree_slot_free
from agentctl.batchmembers import batch_kind
from agentctl.changekind import facts_for
from agentctl.ports import InboxSink, LeaseSet, RunsReader, TimeSource
from agentctl.batchselect import push_candidates
from agentctl.backlogselect import backlog_candidates


def batch_forming(it: Any, depth: Any, waiting: Any) -> bool:
    """Whether this pass forms a batch (none waiting, none open -- or an open deep one still assembling) rather than
    taking the waiting entries."""
    return not waiting and (not it or (depth in DEEP_BATCHES and it["state"] == "assembling"))


def batch_candidates(it: Any, depth: Any, push: Callable[[], list[dict[str, Any]]],
                     backlog: Callable[[], list[dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the push batch's candidates, what is ready): the checked changes owing a verify round, else the queued ones a
    backlog batch would take -- each asked only when the batch is new or of that depth."""
    owing = push() if not it or depth == "verify" else []
    return owing, owing or (backlog() if not it or depth == "full" else [])


def batch_formed(repo: str, d: str, st: Any, t: float, it: Any, reds: Any, depth: Any, *, runs: RunsReader,
                 clock: TimeSource, tick_facts: dict[str, Any], production: dict[str, bool], kept_known: dict[Any, Any],
                 identity_known: dict[Any, Any], overlap_known: dict[Any, Any], inbox: InboxSink, leases: LeaseSet) -> tuple[Any, list[dict[str, Any]], str, list[str]]:
    """(the batch, its ready members, its depth, acts) for a pass with no waiting change: THE PUSH BATCH (checked changes,
    each owing a verify round) before THE BACKLOG BATCH (queued changes). A new batch is made only with a check tree free
    for it (an assembling batch waiting for one holds every solo check behind it, and is held itself past its 5-min
    deadline); the batch is None when there is nothing to form."""
    facts = facts_for(reds, st, tick_facts)
    push, ready = batch_candidates(
        it, depth,
        lambda: push_candidates(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, kept_known=kept_known,
                                overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox),
        lambda: backlog_candidates(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known,
                                   overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox))
    if not it:
        if not ready or not check_tree_slot_free(st, repo, d, leases=leases):
            return None, ready, depth, []
        it = new_batch(st, d, "assembling", depth="verify" if push else "full")
    elif not ready:  # the gate went red, or the changes went their own ways: no batch to assemble
        batch_move(st, it, "landed", {"members": []}, text=f"batch {it['id']}: no {batch_kind(it)} left to form")
        return None, ready, depth, [f"batch {it['id']}: no {batch_kind(it)} left to form"]
    return it, ready, it["data"]["depth"], []

