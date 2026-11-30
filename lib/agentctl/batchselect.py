# agentctl, part `batchselect`: which queued changes make a batch: the backlog and push batches, their candidates and the rounds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.queueknobs import knob_push_batch_min
from agentctl.core import git, remote
from agentctl.batchitem import current_batch
from agentctl.identitychange import identity_model_commits
from agentctl.changekind import red_fix_in_flight
from agentctl.backlogbatchable import push_batchable
from agentctl.backlogselect import batch_max
from agentctl.backlogselect import backlog_candidates, batch_queued
from agentctl.backlogselect import batch_round


def push_candidates(repo: str, d: str, reds: set[str], st: Any, t: float | None = None, facts: dict[str, Any] | None = None, *,
                    clock: TimeSource, identity_known: dict[Any, Any], kept_known: dict[Any, Any], overlap_known: dict[Any, Any],
                    production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> list[dict[str, Any]]:
    """The changes a push batch takes now, oldest first, at most BACKLOG_BATCH_MAX: every change owing a round on main
    (push_batchable) and, with one at least, the queued ones a backlog batch would take (batch_queued); [] at red,
    under a red fix in flight (a fix of an open red, its kind under facts, pushes alone), or below PUSH_BATCH_MIN."""
    rnd = batch_round(d, reds, st, t, facts, tick_facts)
    if not rnd:
        return []
    t, facts, entries = rnd
    if red_fix_in_flight(entries, facts, t, clock=clock, identity_known=identity_known, production=production, runs=runs, inbox=inbox):
        return []
    main = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
    owing = [e for e in entries if push_batchable(st, repo, d, e, t, main, facts, clock=clock, identity_known=identity_known,
                                                  kept_known=kept_known, production=production, runs=runs, inbox=inbox)]
    if not owing:
        return []
    ids = {e["id"] for e in owing}
    out = sorted(owing + [e for e in batch_queued(st, repo, d, entries, facts, t, clock=clock, identity_known=identity_known,
                                                     overlap_known=overlap_known, production=production, runs=runs, inbox=inbox)
                         if e["id"] not in ids],
                 key=lambda e: e["seq"])
    out = drift_serialize(repo, out)[:batch_max()]
    return out if len(out) >= max(2, int(knob_push_batch_min())) else []


def drift_serialize(repo: str, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """After a drift-red batch (an entry marked drift_split waits): at most ONE identity-model change per batch, the
    first in batch order; the rest of the identity changes wait for the next batch, every other change goes now."""
    if not any(e.get("drift_split") for e in batch):
        return batch
    out, ident = [], False
    for e in batch:
        if identity_model_commits(repo, e.get("commits") or []):
            if ident:
                continue
            ident = True
        out.append(e)
    return out


def batch_holds(repo: str, d: str, reds: Any, st: Any, t: float, facts: Any, *, clock: Any, runs: Any,
                identity_known: dict[Any, Any], kept_known: dict[Any, Any], overlap_known: dict[Any, Any],
                production: dict[str, bool], tick_facts: dict[str, Any], inbox: InboxSink) -> tuple[set[str], set[str]]:
    """The ids of the queued changes held back for the next backlog batch and for the next push batch: with no batch
    open, the candidates each would take now."""
    if current_batch(st, d):
        return set(), set()
    backlog = backlog_candidates(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known,
                                 overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    push = push_candidates(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, kept_known=kept_known,
                           overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    return {c["id"] for c in backlog}, {c["id"] for c in push}
