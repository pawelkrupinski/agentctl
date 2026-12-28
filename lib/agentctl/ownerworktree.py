# agentctl, part `ownerworktree`: the family's owner worktree and notebook
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import os
from typing import Any
from agentctl.statefile import note_failure
from agentctl.core import git, git_ok, remote
from agentctl.waitingdir import waiting_state
from agentctl.treeplace import tree_path
from agentctl.worktrees import worktree_exclude


OWNER_NOTEBOOK = "RED-NOTEBOOK.md"


def owner_worktree(repo: str, fam: str, rec: dict[str, Any]) -> str | None:
    """The owner's ONE worktree: the recorded one while it exists, else <clone>-wt-owner-<family>, on the no-log volume when it is there (treeplace; created off
    origin/main, or its branch taken up again). The notebook and RED-INBOX.md are excluded from commits. It is LOCKED
    (`git worktree lock`), which `cleanup` keeps: an owner's tree is clean and its HEAD an ancestor of main between
    commits, so the hourly sweep of merged trees (diskpruner's now) removed it -- once mid-turn (outside-gate turn 67, 2026-11-22T04:01Z: "my
    worktree was deleted mid-turn"), and at 11-21 12:39Z, 19:46Z, 11-22 00:12Z and 04:27Z between turns."""
    if rec.get("worktree") and os.path.isdir(rec["worktree"]):
        lock_owner_worktree(repo, fam, rec["worktree"])
        return rec["worktree"]
    _d, clone, _w = waiting_state(repo)
    slug_ = re.sub(r"[^A-Za-z0-9_.-]", "-", fam)
    wt, branch = tree_path(clone, f"wt-owner-{slug_}"), f"owner-{slug_}"
    if not os.path.isdir(wt):
        git(repo, "worktree", "prune", check=False)
        git(repo, "fetch", "--quiet", remote(), "main", check=False)
        has = git_ok(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
        r = git(repo, "worktree", "add", "-q", *([wt, branch] if has else ["-b", branch, wt, f"{remote()}/main"]),
                check=False)
        if r.returncode != 0:
            return None
    lock_owner_worktree(repo, fam, wt)
    try:
        worktree_exclude(wt, (OWNER_NOTEBOOK, "RED-INBOX.md", "RED-NUDGE.md", "RED-STOP.md"))
    except OSError as e:
        note_failure("worktree exclude not written", e)
    return wt


def lock_owner_worktree(repo: str, fam: str, wt: str) -> None:
    """Lock the owner's worktree against `git worktree remove` / prune (idempotent: an already locked tree refuses
    the lock, which is fine)."""
    git(repo, "worktree", "lock", "--reason", f"agentctl red owner {fam}: its one worktree", wt, check=False)


def ensure_notebook(nb: Any, fam: Any) -> None:
    """The family's notebook file, created once."""
    if not os.path.exists(nb):
        with open(nb, "w") as f:
            f.write(f"# {fam} red family: the owner's notebook\n\nKept by the family's owner session across reds and "
                    "restarts: reproducers, hypotheses tried (and how they ended), what is left.\n")
