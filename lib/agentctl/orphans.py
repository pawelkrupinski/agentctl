# agentctl, part `orphans`: orphaned work: a worktree with commits nothing lands, found, offered to a fixer or escalated
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
import os
from agentctl.clock import wall_epoch
from agentctl.worktrees import worktrees
from agentctl.orphanrefusal import orphan_refusal
from agentctl.orphanbusy import owned_or_set_aside, queued_worktrees, worktrees_in_use
from agentctl.orphankey import orphan_key
from agentctl.orphantree import candidate_tree, idle
from agentctl.orphanlands import land_entries_once, orphan_verdict
from agentctl.blamerefusal import blame_land_refusal, blame_records


def orphan_candidates(repo: str, store: Any, now_: Optional[float] = None, dead: Optional[list[Any]] = None,
                      refused: Optional[list[Any]] = None, lands: Any = None) -> list[Any]:
    """[(worktree, commits, key, last verdict)] of the orphans now. A worktree holding a withdrawn or refuted blame
    revert (blame_land_refusal) is never one: it goes to `dead` [(worktree, why)] when given; one whose work is not for
    landing (orphan_refusal) goes to `refused` [(worktree, key, why)]. lands: the pass's land_entries_once reader."""
    t = now_ if now_ is not None else wall_epoch()  # worktree activity is read off file mtimes and git times
    lands = lands or land_entries_once()
    cwds, landers, live, sessions = worktrees_in_use(repo, store, t)
    records = blame_records(store)
    live |= queued_worktrees(repo, store)
    out = []
    for w in worktrees(repo):
        p = w.get("worktree")
        if not candidate_tree(p, w, repo) or owned_or_set_aside(os.path.realpath(p), landers, live, cwds, sessions) \
                or not idle(repo, p, t):
            continue
        orphan = orphan_of(repo, p, store, records, dead, refused, lands)
        if orphan:
            out.append(orphan)
    return out


def orphan_of(repo: str, p: str, store: Any, records: Any, dead: Optional[list[Any]], refused: Optional[list[Any]],
              lands: Any) -> Optional[tuple[str, Any, str, Optional[str]]]:
    """(worktree, commits, key, last verdict) when its commits are not on main and may be submitted, else None."""
    commits, key = orphan_key(repo, p)
    if not (commits and key):
        return None
    why = blame_land_refusal(p, commits, store, p, records=records)
    if why:  # 2026-11-01: movies-wt-revert-629 submitted as an orphan after its blame was withdrawn
        if dead is not None:
            dead.append((p, why))
        return None
    why = orphan_refusal(p, commits)
    if why:  # 2026-11-06: es-gate-check (check/*, held by the owner) rebased and queued as an orphan
        if refused is not None:
            refused.append((p, key, why))
        return None
    return p, commits, key, orphan_verdict(p, lands)


