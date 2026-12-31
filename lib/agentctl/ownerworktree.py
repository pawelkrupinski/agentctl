# agentctl, part `ownerworktree`: the family's owner worktree and notebook
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import os
from typing import Any, Iterable
from agentctl.statefile import note_failure
from agentctl.core import git, git_ok, remote
from agentctl.waitingdir import waiting_state
from agentctl.treeplace import same_place, tree_path
from agentctl.worktrees import worktree_exclude


OWNER_NOTEBOOK = "RED-NOTEBOOK.md"


def owner_slug(fam: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", fam)


def repo_clone(repo: str) -> str:
    return waiting_state(repo)[1]


def should_relocate(recorded: str, wanted: str, busy_cwds: Iterable[str], clean: bool, wanted_exists: bool,
                    on_volume: bool) -> bool:
    """Whether the recorded owner tree moves to where `tree_path` puts a new one now (the no-log volume): the volume is
    usable (`wanted` is no sibling fallback), the tree is not there already, the target is free, the tree is clean and
    no process stands (cwd) in it. Every path is a real path. Otherwise it stays, and a later restart asks again."""
    if not on_volume or recorded == wanted or wanted_exists or not clean:
        return False
    return not any(c == recorded or c.startswith(recorded + os.sep) for c in busy_cwds)


def settle_recorded_tree(repo: str, fam: str, old: str, wanted: str, busy_cwds: Iterable[str]) -> str:
    """The recorded owner tree, locked, and moved onto the volume when `should_relocate` says it is safe."""
    lock_owner_worktree(repo, fam, old)
    clean = git(old, "status", "--porcelain", check=False).stdout.strip() == ""
    on_volume = not same_place(wanted, f"{repo_clone(repo)}-wt-owner-{owner_slug(fam)}")
    cwds = [os.path.realpath(c) for c in busy_cwds]
    if should_relocate(os.path.realpath(old), wanted, cwds, clean, os.path.lexists(wanted), on_volume):
        return relocate_owner_worktree(repo, fam, old, wanted)
    return old


def relocate_owner_worktree(repo: str, fam: str, recorded: str, wanted: str) -> str:
    """Move the locked recorded tree to `wanted` through git (`worktree unlock`, `move`, lock again): the new path, or
    the recorded one when git refuses (the lock is restored either way)."""
    git(repo, "worktree", "unlock", recorded, check=False)
    moved = git(repo, "worktree", "move", recorded, wanted, check=False).returncode == 0
    final = wanted if moved else recorded
    lock_owner_worktree(repo, fam, final)
    return final


def owner_worktree(repo: str, fam: str, rec: dict[str, Any], busy_cwds: Iterable[str] = ()) -> str | None:
    """The owner's ONE worktree: the recorded one while it exists, else <clone>-wt-owner-<family>, on the no-log volume when it is there (treeplace; created off
    origin/main, or its branch taken up again). The notebook and RED-INBOX.md are excluded from commits. It is LOCKED
    (`git worktree lock`), which `cleanup` keeps: an owner's tree is clean and its HEAD an ancestor of main between
    commits, so the hourly sweep of merged trees (pruner's now) removed it -- once mid-turn (outside-gate turn 67, 2026-11-22T04:01Z: "my
    worktree was deleted mid-turn"), and at 11-21 12:39Z, 19:46Z, 11-22 00:12Z and 04:27Z between turns."""
    slug_ = owner_slug(fam)
    wt, branch = tree_path(repo_clone(repo), f"wt-owner-{slug_}"), f"owner-{slug_}"
    if rec.get("worktree") and os.path.isdir(rec["worktree"]):
        return settle_recorded_tree(repo, fam, rec["worktree"], wt, busy_cwds)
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
