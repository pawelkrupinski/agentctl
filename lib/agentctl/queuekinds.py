# agentctl, part `queuekinds`: the queued changes with their kinds, in THE PRIORITY ORDER: a fix of any open red goes first
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.context import Context
from agentctl.core import attempt
from agentctl.waitingdir import ChangeRecords
from agentctl.changekind import classify_queue, facts_for, kind_order
from agentctl.redgatereds import gate_reds


def classified_queue(repo: str, d: str, st: Any, t: float, *, ctx: Context) -> tuple[Any, Any, Any, list[Any]]:
    """(the gate's reds, the queue facts, each entry's kind, the queued entries in priority order)."""
    reds = attempt(lambda: gate_reds(repo, missing_row_said=ctx.caches.missing_row_said, runs=ctx.runs), set(), catch=(Exception,))
    facts = facts_for(reds, st, ctx.caches.tick_facts)  # A FIX OF ANY OPEN RED GOES FIRST (above): each change's KIND, recorded on its item
    entries = ChangeRecords(st, d).queued()
    kinds = classify_queue(repo, d, entries, facts, t, st, clock=ctx.clock, identity_known=ctx.caches.identity_known, production=ctx.caches.production, runs=ctx.runs)
    todo = sorted(entries, key=lambda e: kind_order(kinds, e))  # THE PRIORITY ORDER (changekind.py PRIORITY)
    return reds, facts, kinds, todo
