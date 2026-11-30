# agentctl, part `batchwaiting`: the waiting changes a batch may take: read again once a red fix was released, and whether a fix waits for a green gate
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.waitingdir import ChangeRecords
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.batch import batch_ready
from agentctl.batchredfixes import release_red_fixes


def gate_fix_waits(repo: str, st: Any, reds: Any, waiting: Any, *, production: dict[str, bool], runs: RunsReader,
                   tick_facts: dict[str, Any], inbox: InboxSink) -> bool:
    """Whether the gate is red and a waiting change names its red (THE RED-LANDING RULE: one that may land on it is
    released to the queue; one that waits beside a production commit naming no red stays)."""
    facts = facts_for(reds, st, tick_facts)
    return bool(reds) and any(may_land_on_red(facts, e, repo, store=st, production=production, runs=runs, inbox=inbox).names_gate_red for e in waiting)


def waiting_after_release(repo: str, d: str, st: Any, t: float, it: Any, reds: Any, *, clock: TimeSource,
                          identity_known: dict[Any, Any], production: dict[str, bool], runs: RunsReader,
                          tick_facts: dict[str, Any], inbox: InboxSink) -> list[dict[str, Any]]:
    """The waiting entries, read again when a red fix was released: at green, or while red when the open red names it
    (release_red_fixes: WR self-heals)."""
    waiting = ChangeRecords(st, d).waiting()
    if (not it or it["state"] in ("blocked-red", "assembling")) and release_red_fixes(
            repo, d, st, reds, waiting, t, clock=clock, identity_known=identity_known, production=production, runs=runs,
            tick_facts=tick_facts, inbox=inbox):
        return ChangeRecords(st, d).waiting()
    return waiting


def batch_ready_now(repo: str, st: Any, it: Any, waiting: Any, reds: Any, fix_waits: bool, *, production: dict[str, bool],
                    runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> Any:
    """The waiting entries a batch may take now: none while a red gate holds them (unless a fix waits for green), none
    for a batch already checking."""
    if (reds and not fix_waits) or (it and it["state"] not in ("blocked-red", "assembling")):
        return []
    return batch_ready(repo, waiting, reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
