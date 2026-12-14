# agentctl, part `orphantree`: a worktree of somebody's work, and whether anybody touched its git dir lately
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, TypeGuard
from agentctl.fixerknobs import knob_orphan_idle
from agentctl.waitingdir import WAITING_BRANCH
from agentctl.worktrees import gitdir_activity
from agentctl.runowners import internal_tree


HOOK_OWNER_MARKER = "owner.pid"  # the movies pre-push hook writes it beside its throwaway `<tmp>/tree`


def tool_check_tree(p: str, w: dict[str, Any], marker_beside: bool) -> bool:
    """A tool's throwaway check tree, nobody's work: the movies pre-push hook's `mktemp -d` + `worktree add --detach
    <tmp>/tree`. A detached worktree named `tree` whose parent holds the hook's owner marker or is a `tmp.*` dir (older
    hooks wrote no marker). A lane's detached worktree is neither."""
    parent = os.path.basename(os.path.dirname(p.rstrip("/")))
    return bool(w.get("detached")) and os.path.basename(p.rstrip("/")) == "tree" and (marker_beside or parent.startswith("tmp."))


def candidate_tree(p: Any, w: dict[str, Any], repo: str) -> TypeGuard[str]:
    """A worktree of somebody's work: not bare, not the repo itself, not one of agentctl's own trees, not a tool's check tree."""
    return (isinstance(p, str) and not w.get("bare") and os.path.realpath(p) != os.path.realpath(repo)
            and not internal_tree(p)
            and not tool_check_tree(p, w, os.path.exists(os.path.join(os.path.dirname(p.rstrip("/")), HOOK_OWNER_MARKER)))
            and not p.endswith((f"-wt-{WAITING_BRANCH}", "-wt-batch")) and os.path.isdir(p))


def idle(repo: str, p: str, t: float) -> bool:
    """Nobody touched its git dir for ORPHAN_IDLE ($AGENTCTL_ORPHAN_IDLE)."""
    return bool(t - (gitdir_activity(repo, p) or 0) >= knob_orphan_idle())
