# agentctl, part `localtree`: the throwaway worktree a local recheck runs in, a killed recheck's tree removed first
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import os
import re
from agentctl.core import git, pid_alive
from agentctl.waitingdir import waiting_state
from agentctl.worktrees import mark_internal, worktrees


def add_recheck_tree(repo: Any, synth: str) -> Any:
    """The recheck tree at the synthesised commit (named by this pid), or None when it could not be added."""
    _d, clone, _w = waiting_state(repo)
    for w in worktrees(repo)[1:]:  # a killed recheck's tree (its pid is gone)
        m = re.fullmatch(re.escape(clone) + r"-wt-recheck-(\d+)", w["worktree"])
        if m and not pid_alive(int(m.group(1))):
            git(repo, "worktree", "remove", "--force", w["worktree"], check=False)
    tree = f"{clone}-wt-recheck-{os.getpid()}"
    if git(repo, "worktree", "add", "-q", "--detach", mark_internal(tree), synth, check=False).returncode != 0:
        return None
    return tree
