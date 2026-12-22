# agentctl, part `queuepushtree`: the tree a change's push runs in: the one it was checked in, else the push tree, each held under its lease
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Optional
from agentctl.core import git
from agentctl.waitingdir import waiting_state
from agentctl.queueslots import check_tree, tree_slot
from agentctl.gitrepo import commit_known
from agentctl.ports import LeaseSet

PUSH_TREE = "push"  # <clone>-wt-check-push, under its own lease; no checker ever takes it (check_tree_slot: 1..N,
# and a red fix's RED_FIX_TREE)


def in_push_tree(st: Any, d: str, e: dict[str, Any], push: Callable[[Any], Optional[str]], *, leases: LeaseSet) -> Optional[str]:
    """`push(tree number)` in the first of the change's own tree and the PUSH TREE whose lease is free, else "busy".
    Its own tree first (its tip and build are there), never checked out under a checker that took the slot since;
    held, the PUSH TREE: a checker holds its slot for its remote run's whole wait (up to CHECK_LEASE_MAX), and a
    push waiting for it sat `busy` 30 min past its deadline (2026-11-06, three changes, every tree held)."""
    for i in (e.get("tree") or 1, PUSH_TREE):
        slot = tree_slot(st, d, i, leases=leases)
        if slot.acquire():
            try:
                return push(i)
            finally:
                slot.release()
    return "busy"


def check_tree_for_push(repo: str, e: dict[str, Any], i: Any) -> str:
    """Tree i (the one the change was checked in, or the push tree) at the change's tip, made when it is missing."""
    _d, clone, _w = waiting_state(repo)
    tree = f"{clone}-wt-check-{i}"
    if not os.path.isdir(tree) or not commit_known(tree, e['tip']):
        tree = check_tree(repo, i, e["tip"])
    git(tree, "checkout", "-q", "--force", "--detach", e["tip"], check=False)
    return tree
