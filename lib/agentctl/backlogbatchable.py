# agentctl, part `backlogbatchable`: the backlog's batchable changes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.context import Context
from agentctl.queueslots import checker_alive
from agentctl.changekind import classify_change, facts_for
from agentctl.redgatereds import gate_reds


def backlog_batchable(st: Any, repo: str, d: str, e: dict[str, Any], t: float, facts: dict[str, Any] | None = None, *, ctx: Context) -> bool:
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
    return kind_of(st, repo, e, facts, t, ctx=ctx)["backlog_batch"] is None


def kind_of(st, repo, e, facts, t, *, ctx):
    """Entry e's kind (changekind.py classify_change) under facts (queue_facts of the gate's reds when None), read as
    it is now: a flag set since the tick began (push_alone, batch_alone, known_red) counts."""
    return classify_change(e, facts if facts is not None else facts_for(gate_reds(repo, ctx=ctx), st, ctx.caches.tick_facts), t, repo, ctx=ctx)
