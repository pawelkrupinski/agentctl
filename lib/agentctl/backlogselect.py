# agentctl, part `backlogselect`: the unbatchable backlog's batch: its minimum and maximum size, the candidates, and what holds them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clock import epoch_now
from agentctl.holdgraph import push_due
from agentctl.queueknobs import knob_backlog_batch_max, knob_backlog_batch_min
from agentctl.waitingdir import ChangeRecords
from agentctl.ports import RunsReader, TimeSource
from agentctl.batchitem import current_batch
from agentctl.changekind import facts_for
from agentctl.backlogbatchable import backlog_batchable
from agentctl.overlapcheck import overlap_hold


def backlog_min():
    return max(2, int(knob_backlog_batch_min()))


def backlog_candidates(repo, d, reds, st, t=None, facts=None, *, clock, identity_known, missing_row_said, overlap_known,
                       production, runs, tick_facts):
    """The queued changes a backlog batch takes now, in queue order, at most BACKLOG_BATCH_MAX; [] while the gate is
    red, a change verifies its combined tree, or fewer than BACKLOG_BATCH_MIN may go. A fix of an open red (its kind
    under facts: queue_facts, read from the store when None) is checked alone."""
    rnd = batch_round(d, reds, st, t, facts, tick_facts)
    if rnd is None:
        return []
    t, facts, entries = rnd
    # THE OLDEST VERIFICATION PUSHES FIRST (queuepush.py) holds the batch too (review 2026-11-18): formed meanwhile, the
    # batch held the verified change's push for its whole check (THE BATCH GOES FIRST), then its push moved main under
    # it and it verified again -- behind the next backlog batch, and the next. No backlog batch while one verifies, or
    # while a checked change's push is due (its verification may have ended since the change tick).
    # A HELD VERIFICATION HOLDS NOTHING (holdgraph.py): nor a push that waits for one
    # A LONE VERIFICATION HOLDS NO BATCH (2026-11-23): one whose round RUNS (its checker alive) is no reason to wait --
    # the batch goes first, and the verified change's push waits for it (batch_goes_first) -- or a head verifying
    # slowly serialises every change behind it. One whose round has not started is a push batch member instead.
    if any(push_due(st, e, t) and not e.get("backlog_batch") for e in entries):  # its push is due at the next tick
        return []
    out = batch_queued(st, repo, d, entries, facts, t, clock=clock, identity_known=identity_known, missing_row_said=missing_row_said,
                       overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts)[:batch_max()]
    return out if len(out) >= backlog_min() else []


def batch_max() -> int:
    return int(knob_backlog_batch_max())


def backlog_held(repo, d, reds, st, t=None, facts=None, *, clock, identity_known, missing_row_said, overlap_known,
                 production, runs, tick_facts):
    """The ids of the queued changes the change tick holds back for the next backlog batch: with no batch open, the
    candidates one would take now."""
    return set() if current_batch(st, d) else {c["id"] for c in backlog_candidates(
        repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, missing_row_said=missing_row_said,
        overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts)}


def batch_queued(st: Any, repo: str, d: str, entries: list[dict[str, Any]], facts: dict[str, Any] | None,
                 t: float, *, clock: TimeSource, identity_known: dict[Any, Any], missing_row_said: set[str],
                 overlap_known: dict[Any, Any], production: dict[str, bool], runs: RunsReader,
                 tick_facts: dict[str, Any]) -> list[dict[str, Any]]:
    """The queued, not-yet-checked entries a batch may take now (backlog_batchable, held behind no change outside it),
    oldest first."""
    def batchable(e: dict[str, Any]) -> Any:
        return backlog_batchable(st, repo, d, e, t, facts, clock=clock, identity_known=identity_known,
                                 missing_row_said=missing_row_said, production=production, runs=runs, tick_facts=tick_facts)
    return sorted((e for e in entries if batchable(e)
                   and not overlap_hold(st, repo, d, e, entries, facts, t, overlap_known=overlap_known, batchable=batchable)), key=lambda e: e["seq"])


def batch_round(d: str, reds: set[str], st: Any, t: float | None, facts: dict[str, Any] | None,
                tick_facts: dict[str, Any]) -> tuple[float, Any, list[dict[str, Any]]] | None:
    """What a backlog or push batch's round reads at a green gate: (now, the queue's facts -- queue_facts, read from
    the store, or the tick's (tick_facts), when None --, its queued entries); None at red: no batch is taken then."""
    if reds:
        return None
    return (t if t is not None else epoch_now()), (facts_for(reds, st, tick_facts) if facts is None else facts), ChangeRecords(st, d).queued()
