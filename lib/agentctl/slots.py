# agentctl, part `slots`: `agentctl land`: the land in a worktree, its loop (dry run, proven push, join) and its stash
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import git
from agentctl.repos import slug
from agentctl.worktreelife import WorktreeGuard
from agentctl.landstash import Interrupted, exit_guard
from agentctl.landrefusals import land_owner_only, land_start_refusal
from agentctl.landqueued import land_queue_subcommand
from agentctl.landworktree import land_in_worktree
from agentctl.landnotlanded import refused


def cmd_land(a: Any, clock: Any, store: Any, *, code_restart: dict[str, Any], fix_replay_proofs: dict[Any, Any], machine: Any, missing_row_said: set[str], never_green_at: dict[Any, Any], production: dict[str, bool], retired: dict[Any, Any], runner: Any, runs: Any, tick_facts: dict[str, Any]) -> Any:
    if getattr(a, "lcmd", None):
        return land_queue_subcommand(a, store, clock=clock, missing_row_said=missing_row_said, runs=runs)
    refused = land_start_refusal(a)
    if refused is not None:
        return refused
    repo = git(a.repo or os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if land_owner_only(repo):
        print(f"NOT LANDED: {slug(repo)} is owner-only (red-repos.json): a red fixer never lands or pushes there. File "
              "your prepared branch with `~/bin/agentctl red owner-push <run> --note \"<what; which units restart>\"` and "
              "end with `BLOCKED ON OWNER: <its one-liner>`.")
        return 1
    with exit_guard(), WorktreeGuard(repo):  # EVERY EXIT PUTS THE WORKTREE BACK: its rebase, stash and lease
        try:
            return land_in_worktree(repo, a, clock, store, code_restart=code_restart, fix_replay_proofs=fix_replay_proofs, machine=machine, missing_row_said=missing_row_said, never_green_at=never_green_at, production=production, retired=retired, runner=runner, runs=runs, tick_facts=tick_facts)
        except Interrupted as ex:
            print(f"NOT LANDED: interrupted by {ex}: its stash, rebase and landing lease were put back; land again",
                  flush=True)
            return 130


