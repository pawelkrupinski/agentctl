# agentctl, part `landworktree`: `agentctl land`'s work in the worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import git, print_error, remote
from agentctl.paths import scratch
from agentctl.land import tool_env
from agentctl.landstash import Stash
from agentctl.landqueued import land_on_branch, land_queued
from agentctl.landfollow import land_followed
from agentctl.landloop import land_rounds


def land_in_worktree(repo, a, clock, store, *, ctx):
    """cmd_land's work in the worktree (stash, rebase, checks, push, watch), under its exit guards."""
    main_ref = f"refs/remotes/{remote()}/main"
    env = tool_env()
    log_path = os.path.join(scratch(), f"agentctl-land-{os.path.basename(repo)}-{os.getpid()}.log")

    def sh(*args):
        return ctx.runner.run(args, cwd=repo, capture_output=True, text=True, env=env)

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
            stash = Stash(repo)
            stash.save()
            print_error(f"stashed local changes as {stash.name} ({stash.sha[:10]})")
        queued = land_queued(repo, main_ref, sh, a, clock, store, ctx=ctx)
        if queued is not None:
            return queued
        rc = land_rounds(repo, main_ref, sh, log_path, a, clock, store, ctx=ctx)
    finally:
        if stash and not stash.restore():
            print(f"WARNING: local changes are in stash {stash.name}, not restored")
    return land_followed(repo, a, rc, clock, store, ctx=ctx)
