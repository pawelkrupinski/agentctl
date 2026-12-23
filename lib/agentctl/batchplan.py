# agentctl, part `batchplan`: the open batch's plan: whether a batch forms now, which changes it takes, and what it is (BatchTick)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, NamedTuple
from functools import partial
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.ports import InboxSink, Item, ItemStore, LeaseSet, QueueStore, RunsReader, TimeSource
from agentctl.conditions import condition_item_of, open_condition, probe_gate_read, run_probe
from agentctl.batchitem import current_batch, new_batch
from agentctl.waiting import GATE_UNREAD, unread_why
from agentctl.batchwaiting import batch_ready_now, gate_fix_waits
from agentctl.batchformed import batch_formed, batch_forming
from agentctl.backlogselect import backlog_min


class BatchTick(NamedTuple):
    """What one pass of batch_step read and decided before it acts on the open batch `it`'s state."""
    repo: str
    d: str
    st: QueueStore
    t: float
    it: dict[str, Any]
    waiting: list[dict[str, Any]]
    reds: set[str]
    ready: list[dict[str, Any]]
    depth: str
    fix_waits: bool


def batch_plan(repo: str, d: str, st: QueueStore, t: float, it: Item | None, reds: set[str], waiting: list[dict[str, Any]], *,
               production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], clock: TimeSource,
               identity_known: dict[Any, Any], kept_known: dict[Any, Any], overlap_known: dict[Any, Any], inbox: InboxSink, leases: LeaseSet) -> tuple[BatchTick | None, list[str]]:
    """(the tick, []) once the batch to act on is chosen -- the open one, or a new one made for what may go now; (None,
    acts) when nothing is to be done: the acts say what the pass did instead. waiting: the waiting entries (read again
    when a red fix was released: batchwaiting.waiting_after_release)."""
    depth = (it or {}).get("data", {}).get("depth") or "fast"
    fix_waits = gate_fix_waits(repo, st, reds, waiting, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    if batch_forming(it, depth, waiting):
        it, ready, depth, acts = batch_formed(repo, d, st, t, it, reds, depth, clock=clock, identity_known=identity_known,
                                              kept_known=kept_known, overlap_known=overlap_known, production=production,
                                              runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
        if it is None:
            return None, acts
    else:
        unread_note(d, reds, waiting, st, inbox=inbox)
        ready = batch_ready_now(repo, st, it, waiting, reds, fix_waits, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    if not it:  # red: a fix waits AND something may land on red now (see BLOCKED BY WHAT MUST WAIT)
        it = new_batch(st, d, "assembling" if ready else "blocked-red")
    return BatchTick(repo, d, st, t, it, waiting, reds, ready, depth, fix_waits), []


def batch_work(st: ItemStore, d: str) -> tuple[Item | None, bool]:
    """(the open batch, whether there is anything for the tick to do): a change waiting, a batch open, or enough queued
    or checked ones for a backlog batch."""
    waiting = ChangeRecords(st, d).waiting()
    it = current_batch(st, d)
    backlog = not waiting and not it and \
        sum(1 for e in ChangeRecords(st, d).queued() if e.get("status") in ("queued", "checked")) >= backlog_min()
    return it, bool(waiting or it or backlog)


def unread_note(d: str, reds: set[str], entries: list[dict[str, Any]], st: ItemStore, *, inbox: InboxSink) -> None:
    """The gate unread while changes wait: once per unread spell, an UNKNOWN inbox entry (they would wait unseen)."""
    if GATE_UNREAD not in reds or condition_item_of(st, "gate-unread-waiting"):
        return
    wlog(d, f"the gate is unread ({unread_why(reds)}): taken as red", st.clock())
    open_condition("UNKNOWN", f"UNKNOWN: the waiting processor cannot read the gate ({unread_why(reds)}); {len(entries)} "
                              "change(s) wait, taken as red. Hand it the token: `~/bin/agentctl land status` from a "
                              "session with the vault unlocked",
                   run_probe(partial(probe_gate_read, now=st.clock), {"since": st.clock()}), [], key="gate-unread-waiting", command="waiting",
                   exit_code=2, cwd=entries[0].get("worktree") if entries else None, store=st, inbox=inbox)
