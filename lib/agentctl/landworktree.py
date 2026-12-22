# agentctl, part `landworktree`: `agentctl land`'s work in the worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import subprocess
from typing import Any, Callable
from agentctl.core import git, print_error, remote
from agentctl.paths import scratch
from agentctl.landstash import Stash
from agentctl.landrun import tool_env
from agentctl.landloop import land_rounds
from agentctl.landfollow import land_followed
from agentctl.landqueued import land_on_branch, land_queued
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, ItemStore, LeaseSet, RunsReader, TimeSource
from agentctl.procrunner import ProcessRunner


def land_in_worktree(repo: str, a: argparse.Namespace, clock: TimeSource, store: ItemStore, *, code_restart: dict[str, Any], fix_replay_proofs: dict[Any, Any],
                     machine: MachineProbe, missing_row_said: set[str], never_green_at: dict[Any, Any], production: dict[str, bool],
                     retired: dict[Any, Any], runner: ProcessRunner, runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> int:
    """cmd_land's work in the worktree (stash, rebase, checks, push, watch), under its exit guards."""
    main_ref = f"refs/remotes/{remote()}/main"
    env = tool_env()
    log_path = os.path.join(scratch(), f"agentctl-land-{os.path.basename(repo)}-{os.getpid()}.log")

    def sh(*args: str) -> subprocess.CompletedProcess[str]:
        return runner.run(args, cwd=repo, capture_output=True, text=True, env=env)

    def landing_step(step: Callable[..., Any]) -> Any:  # one of land_rounds' steps (precheck, land_loop) over this land's arguments
        return step(repo, main_ref, sh, log_path, a, clock, store, fix_replay_proofs=fix_replay_proofs, machine=machine,
                    missing_row_said=missing_row_said, never_green_at=never_green_at, production=production,
                    retired=retired, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)

    dirty = git(repo, "status", "--porcelain", "--untracked-files=no").strip()
    stash = None
    if dirty and not a.stash:
        print(f"NOT LANDED: the working tree has uncommitted changes ({len(dirty.splitlines())} file(s)). Commit them, or "
              "pass --stash to set them aside in a named stash and restore them afterwards.")
        return 1
    if a.branch and not land_on_branch(a.branch, dirty, sh):
        return 1
    try:
        if dirty:
            stash = Stash(repo, clock.time())
            stash_sha = stash.save()
            print_error(f"stashed local changes as {stash.name} ({stash_sha[:10]})")
        queued = land_queued(repo, main_ref, sh, a, clock, store, fix_replay_proofs=fix_replay_proofs, missing_row_said=missing_row_said, runs=runs, inbox=inbox, leases=leases)
        if queued is not None:
            return queued
        rc = land_rounds(repo, a, clock, store, landing_step, leases=leases)
    finally:
        if stash and not stash.restore():
            print(f"WARNING: local changes are in stash {stash.name}, not restored")
    return land_followed(repo, a, rc, clock, store, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)
