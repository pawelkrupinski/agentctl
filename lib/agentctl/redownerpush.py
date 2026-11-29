# agentctl, part `redownerpush`: red owner-push: an owner-only repo's fix, filed from a worktree of the caller's own
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.procs import safe_cwd
from agentctl.redrepos import red_owner_only
from agentctl.ports import InboxSink, RunsReader
from agentctl.worktrees import worktree_of
from agentctl.redtargets import red_targets
from agentctl.redrootcheckout import unfileable_worktree
from agentctl.redownerfile import file_owner_push, owner_push_ahead


def red_owner_push(store: Any, o_r: Any, target: Any, note: Any = "", wt: Any = None, *, runs: RunsReader, inbox: InboxSink) -> Any:
    """(rc, lines) of `red owner-push`: an owner-only repo's fix (red-repos.json; infra, whose push is a deploy), prepared
    on the worktree's local branch, filed with the owner. The red goes to fix-pending with a fix of status `owner` (its
    branch, head and the owner's one-liner) and one escalation reaches the inbox with the command; a green gate run
    verifies it, and unproven after RED_FIX_GIVEUP it is offered again (redpending.FixPending). Never pushes."""
    if not red_owner_only(o_r):
        return 2, [f"NOT FILED: {o_r} is not owner-only (red-repos.json): land the fix with `~/bin/agentctl land`"]
    here = safe_cwd()
    wt = os.path.realpath(wt or worktree_of(here) or here)
    refusal = unfileable_worktree(o_r, wt)
    if refusal:
        return refusal
    ahead, refusal = owner_push_ahead(wt)
    if refusal:
        return refusal
    items = red_targets(store, o_r, target, create=False, runs=runs)
    if not items:
        return 1, [f"NOT FILED: #{target} names no open red of {o_r}"]
    return file_owner_push(store, o_r, wt, items, ahead, note, inbox)
