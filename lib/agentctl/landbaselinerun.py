# agentctl, part `landbaselinerun`: the change's checks run on a worktree of plain main's tree (the known-red baseline's run)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import git, print_error, remote
from agentctl.machine import MachineProbe
from agentctl.waitingdir import waiting_state
from agentctl.worktrees import mark_internal
from agentctl.landrun import run_watched, tool_env
from agentctl.checkslot import check_slot
from agentctl.ports import InboxSink, LeaseSet, TimeSource


def run_on_baseline_tree(repo: str, hook: str, head: str, synth: str, main: str, log_path: str, *, machine: MachineProbe, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> tuple[int | None, str] | None:
    """(rc, output) of the hook's checks run on a detached worktree of `synth` (plain main's tree with the change's
    paths), rc None when it stalled; None when the worktree could not be made."""
    _d, clone, _w = waiting_state(repo)
    tree = f"{clone}-wt-baseline-{os.getpid()}"
    if git(repo, "worktree", "add", "-q", "--detach", mark_internal(tree), synth, check=False).returncode != 0:
        return None
    try:
        print_error(f"the change's checks failed: running them on plain {remote()}/main {main[:10]} (the known-red baseline)")
        with check_slot(repo, f"baseline {main[:10]}", machine=machine, inbox=inbox, leases=leases, clock=clock) as slot:
            rc, out = run_watched([os.path.join(tree, os.path.relpath(hook, repo)), "--checks-only", f"{head}..{synth}"],
                                  tree, {**slot.env(tool_env()), "PREPUSH_BASELINE_DIR": ""}, log_path, "baseline",
                                  sampler=slot.sample, leases=leases)
            slot.done(rc, out)
    finally:
        git(repo, "worktree", "remove", "--force", tree, check=False)
    return rc, out
