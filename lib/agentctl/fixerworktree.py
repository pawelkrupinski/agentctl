# agentctl, part `fixerworktree`: the worktree a dispatched fixer works in: the resumed one, the previous fixer's or a fresh one
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any
from agentctl.worktreelife import fresh_worktree
from agentctl.fixerresume import previous_fixer_tree
from agentctl.fixerdispatchlog import dispatch_log
from agentctl.core import dir_exists


@dataclass(frozen=True)
class DispatchTree:
    """The worktree a fixer is dispatched into (None: refused, `refusal` the logged line saying why), the previous
    fixer's tree it continues (`cont`, or None) and the resume record the fixer is told of."""
    worktree: str | None
    cont: dict[str, Any] | None
    resume: dict[str, Any] | None
    refusal: str


def dispatch_worktree(repo: Any, u: Any, resume: Any, num: Any, now: float) -> DispatchTree:
    """The worktree the fixer works in, or None (the refusal says why): a resumed one, else the previous fixer's with its
    unlanded commits (FIXER CONTINUITY, never a fresh start), else a fresh one."""
    cont = None if resume else previous_fixer_tree(u)
    if resume and resume.get("worktree") and dir_exists(resume["worktree"]):
        return DispatchTree(resume["worktree"], cont, resume, "")
    if cont:
        return DispatchTree(cont["worktree"], cont, {"note": cont["note"]}, "")
    wt, why_not = fresh_worktree(repo, "red", num)
    if wt is None:
        return DispatchTree(None, cont, resume, dispatch_log(u, f"NOT DISPATCHED: {why_not}", now))
    return DispatchTree(wt, cont, resume, "")
