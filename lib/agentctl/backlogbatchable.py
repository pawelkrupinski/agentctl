# agentctl, part `backlogbatchable`: the backlog's batchable changes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.queueslots import checker_alive
from agentctl.queuerecheck import verdict_kept
from agentctl.changekind import classify_change
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.speculation import speculation_of, speculation_standing


def backlog_batchable(st: Any, repo: str, d: str, e: dict[str, Any], t: float, facts: dict[str, Any], *, clock: TimeSource, identity_known: dict[Any, Any], production: dict[str, bool], runs: RunsReader, inbox: InboxSink) -> bool:
    """Whether queued entry e may join a backlog batch now (THE BACKLOG BATCH, above): its KIND lets it (no red fix,
    no --no-batch, no batch_alone, no identity change it cannot tell: changekind.py) and its state does (queued, no verify round, no
    retry due, no own run or live checker)."""
    rem = e.get("remote") or {}
    if e.get("status") != "queued" or e.get("backlog_batch") or e.get("verify") or float(e.get("retry_after") or 0) > t:
        return False
    if rem.get("run") is not None and not rem.get("collected_at"):  # its own run: a checker adopts it
        return False
    if checker_alive(st, e["id"]):
        return False
    return kind_of(repo, e, facts, t, clock=clock, identity_known=identity_known, production=production, runs=runs, inbox=inbox)["backlog_batch"] is None


def batchable_reader(st: Any, repo: str, d: str, t: float, facts: dict[str, Any], *, clock: TimeSource,
                     identity_known: dict[Any, Any], production: dict[str, bool], runs: RunsReader, inbox: InboxSink) -> Callable[[dict[str, Any]], bool]:
    """Whether an entry may join a backlog batch now (backlog_batchable), read at time t under facts."""
    return lambda e: backlog_batchable(st, repo, d, e, t, facts, clock=clock, identity_known=identity_known,
                                       production=production, runs=runs, inbox=inbox)


def kind_of(repo: str, e: dict[str, Any], facts: dict[str, Any], t: float, *, clock: TimeSource, identity_known: dict[Any, Any],
            production: dict[str, bool], runs: RunsReader, inbox: InboxSink) -> dict[str, Any]:
    """Entry e's kind (changekind.py classify_change) under facts, read as it is now: a flag set since the tick began
    (push_alone, batch_alone, known_red) counts."""
    return classify_change(e, facts, t, repo, clock=clock, runs=runs, production=production, identity_known=identity_known, inbox=inbox)


def _queued_owes_verify_round(st: Any, e: Any) -> Any:
    """Whether a queued entry waits for its verify round with no run of its own and no checker on it."""
    rem = e.get("remote") or {}
    if not e.get("verify") or not e.get("full_base"):
        return False
    if rem.get("run") is not None and not rem.get("collected_at"):  # its own run: a checker adopts it
        return False
    return not checker_alive(st, e["id"])


def push_batchable(st: Any, repo: str, d: str, e: dict[str, Any], t: float, main: str, facts: dict[str, Any], *, clock: TimeSource,
                   identity_known: dict[Any, Any], kept_known: dict[Any, Any], production: dict[str, bool],
                   runs: RunsReader, inbox: InboxSink) -> bool:
    """Whether entry e would need a verify round on main (THE PUSH BATCH above) and may share one: its KIND lets it (no
    red fix, no --no-batch, batch_alone, push_alone or known red: changekind.py) and it is checked on an older main, or
    queued for its verify round with no checker on it."""
    if (e.get("backlog_batch") or float(e.get("retry_after") or 0) > t
            or kind_of(repo, e, facts, t, clock=clock, identity_known=identity_known, production=production, runs=runs, inbox=inbox)["push_batch"] is not None):
        return False
    if e.get("status") == "checked":  # one keeping its verdict on main (MINIMAL RECHECKS) owes no verify round, nor
        # one whose speculative verification stands on main or still runs there (speculation.py)
        spec = speculation_standing(e, speculation_of(st.item("change", e["id"])), main, bool(checker_alive(st, e["id"])))
        return bool(e.get("checked_base")) and e["checked_base"] != main and spec == "none" \
            and not verdict_kept(repo, e, main, kept_known)
    return e.get("status") == "queued" and _queued_owes_verify_round(st, e)
