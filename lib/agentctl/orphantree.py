# agentctl, part `orphantree`: a worktree of somebody's work, and whether anybody touched its git dir lately
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, TypeGuard
from agentctl.fixerknobs import knob_orphan_idle
from agentctl.waitingdir import WAITING_BRANCH
from agentctl.worktrees import gitdir_activity
from agentctl.runowners import internal_tree


def candidate_tree(p: Any, w: dict[str, Any], repo: str) -> TypeGuard[str]:
    """A worktree of somebody's work: not bare, not the repo itself, not one of agentctl's own trees."""
    return (isinstance(p, str) and not w.get("bare") and os.path.realpath(p) != os.path.realpath(repo)
            and not internal_tree(p) and not p.endswith((f"-wt-{WAITING_BRANCH}", "-wt-batch")) and os.path.isdir(p))


def idle(repo: str, p: str, t: float) -> bool:
    """Nobody touched its git dir for ORPHAN_IDLE ($AGENTCTL_ORPHAN_IDLE)."""
    return bool(t - (gitdir_activity(repo, p) or 0) >= knob_orphan_idle())
