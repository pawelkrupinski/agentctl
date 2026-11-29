# agentctl, part `batchselect`: which queued changes make a batch: the backlog and push batches, their candidates and the rounds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.queueknobs import knob_push_batch_min
from agentctl.core import git, remote
from agentctl.batchitem import current_batch
from agentctl.queueslots import checker_alive
from agentctl.queuerecheck import verdict_kept
from agentctl.identitychange import identity_model_commits
from agentctl.changekind import red_fix_in_flight
from agentctl.backlogbatchable import kind_of
from agentctl.backlogselect import batch_max
from agentctl.backlogselect import backlog_held, batch_queued
from agentctl.backlogselect import batch_round


def _queued_owes_verify_round(st: Any, e: Any) -> Any:
    """Whether a queued entry waits for its verify round with no run of its own and no checker on it."""
    rem = e.get("remote") or {}
    if not e.get("verify") or not e.get("full_base"):
        return False
    if rem.get("run") is not None and not rem.get("collected_at"):  # its own run: a checker adopts it
        return False
    return not checker_alive(st, e["id"])


def push_batchable(st, repo, d, e, t, main, facts=None, *, clock, identity_known, kept_known, missing_row_said, production, runs, tick_facts):
    """Whether entry e would need a verify round on main (THE PUSH BATCH above) and may share one: its KIND lets it (no
    red fix, no --no-batch, batch_alone, push_alone or known red: changekind.py) and it is checked on an older main, or
    queued for its verify round with no checker on it."""
    if (e.get("backlog_batch") or float(e.get("retry_after") or 0) > t
            or kind_of(st, repo, e, facts, t, clock=clock, identity_known=identity_known, missing_row_said=missing_row_said, production=production, runs=runs, tick_facts=tick_facts)["push_batch"] is not None):
        return False
    if e.get("status") == "checked":  # one keeping its verdict on main (MINIMAL RECHECKS) owes no verify round
        return bool(e.get("checked_base")) and e["checked_base"] != main and not verdict_kept(repo, e, main, kept_known)
    return e.get("status") == "queued" and _queued_owes_verify_round(st, e)


def push_candidates(repo, d, reds, st, t=None, facts=None, *, clock, identity_known, kept_known, missing_row_said,
                    overlap_known, production, runs, tick_facts):
    """The changes a push batch takes now, oldest first, at most BACKLOG_BATCH_MAX: every change owing a round on main
    (push_batchable) and, with one at least, the queued ones a backlog batch would take (batch_queued); [] at red,
    under a red fix in flight (a fix of an open red, its kind under facts, pushes alone), or below PUSH_BATCH_MIN."""
    rnd = batch_round(d, reds, st, t, facts, tick_facts)
    if not rnd:
        return []
    t, facts, entries = rnd
    if red_fix_in_flight(entries, facts, t, clock=clock, identity_known=identity_known, production=production, runs=runs):
        return []
    main = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
    owing = [e for e in entries if push_batchable(st, repo, d, e, t, main, facts, clock=clock, identity_known=identity_known, kept_known=kept_known, missing_row_said=missing_row_said, production=production, runs=runs, tick_facts=tick_facts)]
    if not owing:
        return []
    ids = {e["id"] for e in owing}
    out = sorted(owing + [e for e in batch_queued(st, repo, d, entries, facts, t, clock=clock, identity_known=identity_known,
                                                     missing_row_said=missing_row_said, overlap_known=overlap_known,
                                                     production=production, runs=runs, tick_facts=tick_facts) if e["id"] not in ids],
                 key=lambda e: e["seq"])
    out = drift_serialize(repo, out)[:batch_max()]
    return out if len(out) >= max(2, int(knob_push_batch_min())) else []


def push_held(repo, d, reds, st, t=None, facts=None, *, clock, identity_known, kept_known, missing_row_said, overlap_known,
              production, runs, tick_facts):
    """The ids of the changes the change tick holds back for the next push batch: with no batch open, the candidates
    one would take now."""
    return set() if current_batch(st, d) else {c["id"] for c in push_candidates(
        repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, kept_known=kept_known,
        missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs, tick_facts=tick_facts)}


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
                identity_known: dict[Any, Any], kept_known: dict[Any, Any], missing_row_said: set[str],
                overlap_known: dict[Any, Any], production: dict[str, bool], tick_facts: dict[str, Any]) -> tuple[set[str], set[str]]:
    """The ids of the queued changes held back for the next backlog batch and for the next push batch."""
    return (backlog_held(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known,
                         missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs,
                         tick_facts=tick_facts),
            push_held(repo, d, reds, st, t, facts, clock=clock, identity_known=identity_known, kept_known=kept_known,
                      missing_row_said=missing_row_said, overlap_known=overlap_known, production=production, runs=runs,
                      tick_facts=tick_facts))
