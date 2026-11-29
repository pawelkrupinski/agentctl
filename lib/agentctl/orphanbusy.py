# agentctl, part `orphanbusy`: who works in a worktree: a process, a lander, a live lease or session, a queued change; or it is set aside
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from typing import Any
import json
from agentctl.clock import epoch_now
from agentctl.core import attempt
from agentctl.procs import process_cwds
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.sessionpaths import session_worktrees
from agentctl.worktrees import worktrees
from agentctl.fixerblockers import land_cwds
from agentctl.superseded import superseded_mark
from agentctl.park import parked_mark


def live_lease_worktrees(store: Any) -> set[str]:
    """The worktrees a live lease names (a fixer's, an interactive claim's): somebody works there."""
    out, t = set(), epoch_now()
    for r in store.list():
        if r["holder"] and r["expires_at"] > t:
            wt = (json.loads(r["meta"] or "{}") or {}).get("worktree")
            if wt:
                out.add(os.path.realpath(wt))
    return out


def worktrees_in_use(repo: str, store: Any, t: float) -> tuple[set[str], set[str], set[str], dict[Any, Any]]:
    """(the processes' cwds, the landers' cwds, the worktrees a live lease names, those a live session works in)."""
    catch = (Exception, SystemExit)
    cwds = attempt(lambda: {os.path.realpath(c) for c in process_cwds().values()}, set(), catch=catch)
    landers = attempt(lambda: {os.path.realpath(w) for w in land_cwds()}, set(), catch=catch)
    live = live_lease_worktrees(store)
    sessions: dict[Any, Any] = attempt(lambda: session_worktrees([w.get("worktree") for w in worktrees(repo)], t), {},
                                       catch=catch)
    return cwds, landers, live, sessions


def queued_worktrees(repo: str, store: Any) -> set[str]:
    """The worktrees of the changes in the land queue (queued, checking, waiting): none of them is orphaned."""
    with suppress(Exception, SystemExit):
        d, _c, _w = waiting_state(repo)
        return {os.path.realpath(e.get("worktree") or "") for e in ChangeRecords(store, d).every()
                if e.get("status") in ("queued", "checking", "waiting")}
    return set()


def owned_or_set_aside(rp: str, landers: set[str], live: set[str], cwds: set[str], sessions: dict[Any, Any]) -> bool:
    """Somebody works in it (a land, a live lease, a process, a live Claude session), or it is set aside: its work went
    into another change (superseded_duty closes it when that lands), or it is parked for a reason (park_duty
    re-surfaces it when its condition is met)."""
    if rp in landers or rp in live or any(c == rp or c.startswith(rp + "/") for c in cwds):
        return True
    return bool(superseded_mark(rp) or parked_mark(rp) or rp in sessions)


