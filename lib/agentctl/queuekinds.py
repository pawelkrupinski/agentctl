# agentctl, part `queuekinds`: the queued changes with their kinds, in THE PRIORITY ORDER: a fix of any open red goes first
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, NamedTuple
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.core import attempt
from agentctl.waitingdir import ChangeRecords
from agentctl.changekind import classify_queue, facts_for, kind_order
from agentctl.redgatereds import gate_reds
from agentctl.holdgraph import stack_map
from agentctl.queuehold import break_hold_cycles
from agentctl.queuenewest import newest_entries


class TickQueue(NamedTuple):
    """The queue as one tick of the change items reads it: the gate's reds, the queue facts, each entry's kind, the queued
    entries in priority order, the newest entry per worktree and branch (the ones that run), the lines said breaking a hold
    cycle, and each stacked entry's parent."""
    reds: Any
    facts: Any
    kinds: Any
    todo: list[Any]
    newest: Any
    did: list[str]
    stacks: Any


def classified_queue(repo: str, d: str, st: Any, t: float, *, clock: TimeSource, identity_known: dict[Any, Any],
                     missing_row_said: set[str], production: dict[str, bool], runs: RunsReader,
                     tick_facts: dict[str, Any], inbox: InboxSink) -> TickQueue:
    """The queue as the tick reads it (TickQueue): kinds classified, the entries in priority order, hold cycles broken."""
    reds = attempt(lambda: gate_reds(repo, missing_row_said=missing_row_said, runs=runs, now=t), set(), catch=(Exception,))
    facts = facts_for(reds, st, tick_facts)  # A FIX OF ANY OPEN RED GOES FIRST (above): each change's KIND, recorded on its item
    entries = ChangeRecords(st, d).queued()
    kinds = classify_queue(repo, d, entries, facts, t, st, clock=clock, identity_known=identity_known, production=production, runs=runs, inbox=inbox)
    todo = sorted(entries, key=lambda e: kind_order(kinds, e))  # THE PRIORITY ORDER (changekind.py PRIORITY)
    newest = newest_entries(st, d, todo)
    did = break_hold_cycles(st, d, newest)  # A HOLD CYCLE IS BROKEN (holdgraph.py)
    stacks = stack_map(todo, ChangeRecords(st, d).every())  # A STACKED CHANGE WAITS FOR ITS PARENT
    return TickQueue(reds, facts, kinds, todo, newest, did, stacks)
