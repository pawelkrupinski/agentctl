# agentctl, part `redrootcheckout`: a repo's own clone, the root checkout, which a claim or an owner push never names as its worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import git, print_error
from agentctl.repos import movies_repo_path, repo_path_for, scan_repo_for, slug
from agentctl.paths import tilde


def root_checkout(wt: Any, o_r: Any) -> Any:
    """True for a repo's own clone (the root checkout): a claim names a worktree of its own (audit #3)."""
    roots = set()
    for f in (lambda: scan_repo_for(o_r), lambda: repo_path_for(o_r), movies_repo_path):
        try:
            root = f()
            if root is None:
                raise LookupError("no clone on this machine")
            roots.add(os.path.realpath(root))
        except (Exception, SystemExit) as e:
            print_error(f"red claim: a repo root could not be found ({str(e)[:160]})")
    return os.path.realpath(wt) in roots


def unfileable_worktree(o_r: Any, wt: Any) -> Any:
    """(rc, lines) refusing worktree wt as the source of an owner push for o_r (not a worktree of one's own, a clone of
    another repo, uncommitted changes), or None."""
    if not os.path.isdir(wt) or root_checkout(wt, o_r):
        return 2, [f"NOT FILED: {tilde(wt)} is not a worktree of your own: `--worktree <yours>`"]
    try:
        if slug(wt) != o_r:
            return 2, [f"NOT FILED: {tilde(wt)} is a clone of {slug(wt)}, not {o_r}"]
    except (Exception, SystemExit) as e:
        return 2, [f"NOT FILED: {tilde(wt)} is no clone of {o_r} ({str(e)[:120]})"]
    if git(wt, "status", "--porcelain", "--untracked-files=no", check=False).stdout.strip():
        return 1, ["NOT FILED: the worktree has uncommitted changes: commit each step first"]
    return None
