# agentctl, part `redclaim`: interactive holders: claim, beat, release a red; `red owner-push`, an owner-only repo's fix
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.procs import safe_cwd
from agentctl.paths import tilde
from agentctl.fixerrecords import own_fixer_record_path
from agentctl.ports import RunsReader
from agentctl.worktrees import claimant, worktree_of
from agentctl.redtargets import red_targets
from agentctl.redfixerclaim import fixer_claim
from agentctl.redclaimone import claim_one
from agentctl.redrootcheckout import root_checkout


def _claim_worktree(wt: str | None, fixer_wt: str | None, here: str) -> str:
    """The worktree a claim is renewed by: the one named, the fixer record's, the cwd's, the cwd itself."""
    return os.path.realpath(wt or fixer_wt or worktree_of(here) or here)


def red_claim(store: Any, o_r: Any, target: Any, note: str = "", wt: Any = None, *, runs: RunsReader) -> tuple[int, list[str]]:
    """(rc, lines): the red's lease to the caller (a claim, renewed by its worktree's activity). Inside a dispatched
    fixer, a red its wrapper already holds (its own, or a family / run sibling under the same holder) gets the fixer's
    note; ANY OTHER red N is claimed for the fixer, in its worktree -- how a fixer (the convergence family's) takes a
    second red."""
    own = own_fixer_record_path()
    here = safe_cwd()
    noted, items, rec_wt = fixer_claim(store, o_r, target, note, own, runs=runs) if own else (None, None, None)
    if noted:
        return noted
    wt = _claim_worktree(wt, rec_wt, here)
    if root_checkout(wt, o_r) or not os.path.isdir(wt):
        return 2, [f"NOT CLAIMED: {tilde(wt)} is not a worktree of your own (a claim is renewed by its worktree's "
                   "activity; the root checkout counts for nobody): `--worktree <your worktree>`"]
    items = items if own else red_targets(store, o_r, target, runs=runs)
    if not items:
        return 1, [f"NOT CLAIMED: #{target} names no red on main"]
    who = claimant(here)
    claims = [claim_one(store, it, f"laptop:claim:{who}@{wt}", wt, who, note, own) for it in items]
    return max(rc for rc, _line in claims), [line for _rc, line in claims]


