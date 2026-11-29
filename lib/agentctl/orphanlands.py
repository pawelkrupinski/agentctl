# agentctl, part `orphanlands`: an orphan's land entries in the inbox: the newest final verdict of its worktree or its re-land tree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Optional
from agentctl.inboxentry import inbox_entries
from agentctl.relandtree import reland_tree_path


def land_entries_by_cwd(entries: Optional[list[dict[str, Any]]] = None) -> dict[str, list[dict[str, Any]]]:
    """{realpath of a cwd: its land/waiting inbox entries, oldest first}."""
    out: dict[str, list[dict[str, Any]]] = {}
    for e in inbox_entries() if entries is None else entries:
        if e.get("command") in ("land", "waiting"):
            out.setdefault(os.path.realpath(str(e.get("cwd") or "")), []).append(e)
    return out


def land_entries_once() -> Callable[[], dict[str, list[dict[str, Any]]]]:
    """land_entries_by_cwd, read on first use and kept for the caller's pass: the inbox is thousands of files (7849 on
    2026-11-07, ~2.4 s a read), and an orphan pass asks it of every orphan twice or more (review 2026-11-07)."""
    memo: list[dict[str, list[dict[str, Any]]]] = []

    def get() -> dict[str, list[dict[str, Any]]]:
        if not memo:
            memo.append(land_entries_by_cwd())
        return memo[0]
    return get


def last_land_entry(wt: str, lands: Any = None) -> Optional[dict[str, Any]]:
    """The newest final land entry in the inbox for this worktree, or None. lands: a land_entries_once reader."""
    es = [e for e in (lands or land_entries_once())().get(os.path.realpath(wt)) or [] if e.get("final", True)]
    return es[-1] if es else None


def orphan_land_entry(wt: str, lands: Any = None) -> Optional[dict[str, Any]]:
    """The newest final land entry for the orphan: from its own worktree or the throwaway tree its re-land ran in."""
    lands = lands or land_entries_once()
    es = [e for e in (last_land_entry(wt, lands), last_land_entry(reland_tree_path(wt), lands)) if e]
    return max(es, key=lambda e: float(e.get("at") or 0)) if es else None


def orphan_verdict(wt: str, lands: Any = None) -> Optional[str]:
    """The newest final land verdict for the orphan (orphan_land_entry's), or None."""
    e = orphan_land_entry(wt, lands)
    return str(e.get("verdict") or "") if e else None


# LAND INTENT (2026-11-06, es-gate-check: queued though nobody had ever asked to land it). Orphan duty submits only
# work its author once meant to land: a worktree that ran `agentctl land` itself (a land entry in the inbox with that
# cwd) or has a change item of its own. A worktree that never did -- an agent that died mid-task, a check or design
# tree -- goes to a person (UNLANDED ORPHAN) instead: nothing lands that its author did not ask to land.
def land_intent(wt: str, items: Optional[dict[str, Any]] = None, lands: Any = None) -> bool:
    if (items or {}).get("last"):
        return True
    return bool((lands or land_entries_once())().get(os.path.realpath(wt)))
