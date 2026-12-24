# agentctl, part `fixerlandwatch`: land as you go: nudging, then escalating a fixer's unlanded commits
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from collections.abc import Iterator
from typing import Any
from agentctl.clock import wall_epoch
from agentctl.queueknobs import knob_fixer_land_watch
from agentctl.repos import red_repo_of
from agentctl.fixerrecords import fixer_records
from agentctl.redrepos import red_owner_only
from agentctl.fixerlandlook import FixerLandWatch
from agentctl.ports import InboxSink
from agentctl.core import dir_exists


class LandWatchPace:
    """When the fixers' landing look last ran: one per sync loop, made where the loop's steps are wired (syncsteps.py),
    so no module holds it between loops."""

    def __init__(self, last: float = 0.0) -> None:
        self.last = last

    def __repr__(self) -> str:
        return f"LandWatchPace(last={self.last})"

    def due(self, t: float, interval: float) -> bool:
        """True, and the look is stamped, when `interval` seconds have passed since the last one."""
        if t - self.last < interval:
            return False
        self.last = t
        return True


def fixer_watched(rec: Any) -> Any:
    """Whether a fixer's worktree is under LAND AS YOU GO: it is alive and its worktree is there, and its commits are
    landed by it (not filed with `red owner-push`)."""
    wt = rec.get("worktree")
    if not rec.get("alive") or not wt or not dir_exists(wt):
        return False
    return not red_owner_only(red_repo_of(rec))


def watched_fixer_records() -> Iterator[dict[str, Any]]:
    """The records of the fixers under LAND AS YOU GO, each judged as the look reaches it."""
    for r in fixer_records():
        if fixer_watched(r):
            yield r


def fixers_land_watch(now_: Any = None, force: Any = False, *, pace: LandWatchPace, inbox: InboxSink) -> Any:
    t = now_ if now_ is not None else wall_epoch()  # against git author times
    if not force and not pace.due(t, knob_fixer_land_watch()):
        return []
    pace.last = t
    out = []
    for r in watched_fixer_records():
        out += FixerLandWatch(r, t, inbox=inbox).step()
    return out
