# agentctl, part `queuechangewaits`: a queued change waits for another: its stack parent, an older change it overlaps, or its retry time
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable
from agentctl.ports import InboxSink, ItemStore, RunsReader, TimeSource
import re
from agentctl.timefmt import day_hhmmz, hhmmz
from agentctl.holdgraph import OPEN_PARENT_STATES
from agentctl.core import host_role
from agentctl.queuehold import expire_idle_hold, idle_hold_expired, note_hold
from agentctl.overlapcheck import OverlapHold, hold_for_overlap, overlap_hold
from agentctl.backlogbatchable import batchable_reader


def stacked_wait(st: ItemStore, t: float, e: dict[str, Any], parent: dict[str, Any], said_to: dict[Any, Any]) -> list[str]:
    """Queued change e waits for its parent (holdgraph.py): its hold recorded, the line said once per parent."""
    why = (f"its check waits for {parent['id']} ({parent.get('status')}), which its branch is stacked on: it lands "
           "after it, checked once on top of it")
    note_hold(st, e, "stacked", why, t, blocker=parent["id"])
    said = said_to.get((e["id"], "stacked")) == parent["id"]
    said_to[(e["id"], "stacked")] = parent["id"]
    return [] if said else [f"{e['id']}: {why}"]


def queued_waiting_on_changes(repo: str, d: str, st: Any, t: float, e: dict[str, Any], fix: bool, todo: list[dict[str, Any]],
                              facts: dict[str, Any], stacks: dict[str, dict[str, Any]], *, behind_said: dict[Any, Any],
                              clock: TimeSource, identity_known: dict[Any, Any], overlap_known: dict[Any, Any],
                              production: dict[str, bool], runs: RunsReader, inbox: InboxSink) -> tuple[list[str], bool]:
    """(the tick's lines, whether queued change e waits for its stack parent or an older change it overlaps), its hold
    recorded; a red fix waits for neither (told of a conflict all the same)."""
    parent = None if fix else stacks.get(e["id"])
    if parent is not None and parent.get("status") in OPEN_PARENT_STATES \
            and parent["id"] not in (e.get("cycle_ignore") or []):
        return stacked_wait(st, t, e, parent, behind_said), True
    hold, did = live_overlap_hold(
        repo, d, st, t, e, fix, todo, facts, stacks, overlap_known=overlap_known,
        batchable=batchable_reader(st, repo, d, t, facts, clock=clock, identity_known=identity_known, production=production,
                                   runs=runs, inbox=inbox))
    if hold and fix:  # a red fix never waits: its author is told of a conflict, and it goes on
        return hold_for_overlap(st, d, e, *hold, behind_said, waits=False, repo=repo), False
    if not hold:
        return did, False
    o, shared = hold[0], hold[1]
    did += hold_for_overlap(st, d, e, *hold, behind_said, repo=repo)
    note_hold(st, e, "overlap", f"its check waits for {o['id']} ({o.get('status')}): both change "
              f"{', '.join(shared[:3])}" + (f" (+{len(shared) - 3} more)" if len(shared) > 3 else ""), t,
              blocker=o["id"], files=shared[:10])
    return did, True


def live_overlap_hold(repo: str, d: str, st: Any, t: float, e: dict[str, Any], fix: object, todo: list[dict[str, Any]],
                      facts: Any, stacks: dict[str, dict[str, Any]], *, overlap_known: dict[Any, Any],
                      batchable: Callable[[dict[str, Any]], Any]) -> tuple[OverlapHold | None, list[str]]:
    """(the overlap hold queued change e waits under, the lines said): every blocker whose hold on it expired (AN IDLE
    HOLDER'S HOLD EXPIRES, queuehold.py) let go of first -- one at a time, each for good, so the walk ends."""
    def held() -> OverlapHold | None:
        return overlap_hold(st, repo, d, e, todo, facts, t, stacks, overlap_known=overlap_known, batchable=batchable)
    hold, did = held(), []
    while hold and not fix and idle_hold_expired(st, e, hold[0], t):
        did.append(expire_idle_hold(st, d, e, hold[0], t))
        hold = held()
    return hold, did


def retry_hold(e: dict[str, Any]) -> tuple[str, str]:
    """(kind, why) of a queued change waiting for its retry_after (retry_hold_words), its worktree looked at first."""
    wt = e.get("worktree") or ""
    return retry_hold_words(e, os.path.isdir(wt) if wt else False, host_role())


def retry_hold_words(e: dict[str, Any], worktree_there: bool, role: str) -> tuple[str, str]:
    """(kind, why) of a queued change waiting for its retry_after: an infra re-queue's retry, or -- a REGEN NEEDED
    hold (regen_hold) -- its agent's regeneration, which no time brings (2026-11-20, phase8-units: `held: its check is
    retried at 12:03Z (an infra failure)`, read as a retry long overdue: it was the regen hold's end, the next day).
    worktree_there: its worktree is a directory here; role: this host's (the server holds none of the laptop's
    worktrees, so it never calls one gone). Pure."""
    hold = e.get("regen_hold") or {}
    if hold:
        wt = e.get("worktree") or ""
        gone = "" if not wt or worktree_there or role == "server" else f"; its worktree {wt} is gone"
        return "regen", (f"its check waits for its agent's regeneration of {', '.join(hold.get('files') or [])}: "
                         f"`{hold.get('cmd')}` (run again at {day_hhmmz(e['retry_after'])} "
                         f"if unanswered; never rejected for it){gone}")
    why = re.sub(r"^infra:\s*", "", str(e.get("why") or "")).strip()
    return "retry", f"its check is retried at {hhmmz(e['retry_after'])} (an infra failure{': ' + why[:200] if why else ''})"
