# agentctl, part `slots`: `agentctl land`: the land in a worktree, its loop (dry run, proven push, join) and its stash
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable
from agentctl.core import git
from agentctl.worktreelife import WorktreeGuard
from agentctl.landstash import Interrupted, exit_guard
from agentctl.landrefusals import land_owner_refusal, land_start_refusal
from agentctl.landqueued import land_queue_subcommand
from agentctl.ports import RunsReader


def cmd_land(a: Any, clock: Any, store: Any, *, missing_row_said: set[str], runs: RunsReader,
             land_here: Callable[[str, Any], Any]) -> Any:
    """`agentctl land`: the queue's subcommands, else the land's refusals, then `land_here(repo, a)`
    (landworktree.land_in_worktree, wired by the composition root) under the worktree's exit guards."""
    if getattr(a, "lcmd", None):
        return land_queue_subcommand(a, store, clock=clock, missing_row_said=missing_row_said, runs=runs)
    refused = land_start_refusal(a)
    if refused is not None:
        return refused
    repo = git(a.repo or os.getcwd(), "rev-parse", "--show-toplevel").strip()
    owner_refusal = land_owner_refusal(repo)
    if owner_refusal is not None:
        return owner_refusal
    with exit_guard(), WorktreeGuard(repo):  # EVERY EXIT PUTS THE WORKTREE BACK: its rebase, stash and lease
        try:
            return land_here(repo, a)
        except Interrupted as ex:
            print(f"NOT LANDED: interrupted by {ex}: its stash, rebase and landing lease were put back; land again",
                  flush=True)
            return 130


