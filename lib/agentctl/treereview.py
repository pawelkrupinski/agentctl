# agentctl, part `treereview`: which worktrees are the cleanup's to remove: each tree's verdict (in use, unclean, flagged, on main by git) and the measure's plan
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import datetime
from typing import Any, Callable
from agentctl.clock import Stopwatch, stopwatch, wall_epoch
from agentctl.timefmt import now
from agentctl.tickknobs import knob_cleanup_item_timeout
from agentctl.core import PROTECTED_BRANCHES, git, print_error, remote
from agentctl.procs import process_cwds
from agentctl.forge import forge_branches
from agentctl.worktrees import CACHE_TREES, gitdir_activity, merged_reason, worktrees
from agentctl.forge import forge_branch_sha, forge_delete_branch
from agentctl.deletions import log_deletion


DEADLINE_NOTE = "not looked at: the cleanup's deadline passed"


class TreeReview:
    """One cleanup pass's decision about each linked worktree, a method per stage: the tree's flags, whether it is in
    use, its own git reads (status, merged). The first stage with an answer decides."""

    def __init__(self, repo: str, main: str, min_age_h: float, cwds: dict[int, str], include_caches: bool,
                 until: Stopwatch | None) -> None:
        self.repo, self.main, self.min_age_h, self.cwds = repo, main, min_age_h, cwds
        self.include_caches, self.until = include_caches, until
        self.item = knob_cleanup_item_timeout()

    def verdict(self, w: dict[str, Any]) -> tuple[str, str, str | None, str, str]:
        """(action, wt, branch, sha, reason) of linked worktree entry w."""
        path, sha = w["worktree"], w.get("HEAD", "")
        branch = w.get("branch", "").removeprefix("refs/heads/") or None
        if cleanup_left(self.until) <= 0:
            return ("stop", path, branch, sha, DEADLINE_NOTE)
        why = self.flagged(w, path, branch) or self.in_use(path)
        if why:
            return ("skip", path, branch, sha, why)
        action, why = self.by_git(path, sha)
        return (action, path, branch, sha, why)

    def flagged(self, w: dict[str, Any], path: str, branch: str | None) -> str | None:
        """Why the tree is not touched by what it is (locked, protected, a tool cache, missing), or None."""
        return flag_reason(w, path, branch, self.include_caches, os.path.isdir(path))

    def in_use(self, path: str) -> str | None:
        """Why the tree is not touched by what uses it (a process in it, recent git activity), or None."""
        return use_reason(busy_pids(self.cwds, path), gitdir_activity(self.repo, path), wall_epoch(), self.min_age_h)

    def unclean(self, path: str) -> str | None:
        """Why `git status` says the tree is not clean (or could not say), or None."""
        dirty = git(self.repo, "-C", path, "status", "--porcelain", "--untracked-files=all", check=False, timeout=self.item)
        return unclean_reason(dirty.returncode, dirty.stdout, self.item)

    def by_git(self, path: str, sha: str) -> tuple[str, str]:
        """(action, reason) from the tree's own git reads: dirty, then merged into main."""
        t0 = stopwatch()
        why = self.unclean(path)
        if why:
            return "skip", why
        if cleanup_left(self.until) <= 0:
            return "stop", DEADLINE_NOTE
        why = merged_reason(self.repo, sha, self.main)
        if not why:
            n = git(self.repo, "rev-list", "--count", f"{self.main}..{sha}", check=False, timeout=self.item).stdout.strip() or "?"
            return "skip", f"unmerged ({n} commit(s) not on {remote()}/main)"
        if t0.elapsed() > 30:
            print_error(f"cleanup: {path} took {t0.elapsed():.0f} s to decide")
        return "delete", why


def flag_reason(w: dict[str, Any], path: str, branch: str | None, include_caches: bool, is_dir: bool) -> str | None:
    """Why a worktree entry `w` is not touched by what it is (locked, on a protected branch, in a tool cache tree, its
    directory missing -- `is_dir`), or None."""
    if "locked" in w:
        return "locked"
    if branch in PROTECTED_BRANCHES:
        return f"on {branch}"
    if path.startswith(CACHE_TREES) and not include_caches:
        return "tool cache tree (--include-caches to consider)"
    if "prunable" in w or not is_dir:
        return "directory missing (prunable; not touched)"
    return None


def use_reason(busy: list[int], activity: float | None, now_epoch: float, min_age_h: float) -> str | None:
    """Why a tree is in use: a process in it (`busy` pids), or git activity (`activity`, the epoch of the last) within
    `min_age_h` of `now_epoch`; None when neither."""
    if busy:
        return f"in use by pid {busy[:3]}"
    if activity and now_epoch - activity < min_age_h * 3600:
        return f"active {int((now_epoch - activity) / 60)} min ago"
    return None


def busy_pids(cwds: dict[int, str], path: str) -> list[int]:
    """The pids whose cwd is path or inside it."""
    return [p for p, c in cwds.items() if c == path or c.startswith(path + "/")]


def unclean_reason(returncode: int, stdout: str, item_timeout: float) -> str | None:
    """Why a `git status --porcelain` answer says the tree is not clean (or could not say), or None when it is clean."""
    if returncode == 124:
        return f"undecided: git status took over {item_timeout:g} s (looked at again next pass)"
    if returncode != 0:
        return "git status failed"
    if stdout.strip():
        return f"dirty ({len(stdout.splitlines())} changed/untracked)"
    return None


def plan_worktrees(repo: str, main: str, min_age_h: float, cwds: dict[int, str], include_caches: bool = False,
                   until: Stopwatch | None = None) -> list[tuple[str, str, str | None, str, str]]:
    """[(action, wt, branch, sha, reason)] where action is 'delete' or 'skip' -- 'stop' for every tree not looked at
    once the deadline (`until`, a Stopwatch) passed."""
    wts = worktrees(repo)
    review = TreeReview(repo, main, min_age_h, cwds, include_caches, until)
    return [review.verdict(w) for w in wts[1:]]  # the first entry is the main checkout


def still_in_use(repo: str, path: str) -> str | None:
    """Why worktree `path` must be kept after all, read now (not at plan time), or None."""
    return keep_reason(worktree_entry(worktrees(repo), path), path, process_cwds())


def worktree_entry(entries: list[dict[str, Any]], path: str) -> dict[str, Any] | None:
    """The entry of git's worktree list for `path`, None when it names none."""
    return next((w for w in entries if w["worktree"] == path), None)


def keep_reason(entry: dict[str, Any] | None, path: str, cwds: dict[int, str]) -> str | None:
    """Why worktree `path` must be kept after all: its entry gone from git's list (None), locked, or a process in it; else
    None (no gitdir-activity re-read: the plan's own `git status` refreshed the index's mtime)."""
    if entry is None:
        return "gone"
    if "locked" in entry:
        return "locked"
    busy = busy_pids(cwds, path)
    if busy:
        return f"in use by pid {busy[:3]}"
    return None


def plan_measure(o_r: str, runs_for: Callable[[str], list[dict[str, Any]]],
                 now_: datetime.datetime | None = None) -> list[tuple[str, str, str, str]]:
    """Remote measure/* branches: [(action, name, sha, reason)]. runs_for(name) -> list of run dicts."""
    judged_at = _now_or(now_)
    return [measure_decision(name, sha, when, runs_for(name), judged_at) for name, sha, when in forge_branches(o_r, "measure/")]


def _now_or(now_: datetime.datetime | None) -> datetime.datetime:
    """The time given, else the clock's."""
    return now_ or now()


def measure_decision(name: str, sha: str, commit_time: datetime.datetime, runs: list[dict[str, Any]],
                     now_: datetime.datetime) -> tuple[str, str, str, str]:
    if not name.startswith("measure/"):
        return ("skip", name, sha, "not a measure/ branch")
    active = [r for r in runs if r.get("status") != "completed"]
    if active:
        return ("skip", name, sha, f"run {active[0].get('databaseId')} {active[0].get('status')}")
    if runs:
        return ("delete", name, sha, f"{len(runs)} run(s) finished")
    age_h = (now_ - commit_time).total_seconds() / 3600
    if age_h > 24:
        return ("delete", name, sha, f"no runs, {age_h:.0f}h old")
    return ("skip", name, sha, f"no runs yet, {age_h:.1f}h old")


def cleanup_left(until: Stopwatch | None) -> float:
    """Seconds left before the cleanup's deadline (a Stopwatch bounded by it); inf without one."""
    return float("inf") if until is None else until.left()


def delete_measured_branch(o_r: str, bname: str, sha: str, why: str, now: float) -> int:
    """A finished measure branch deleted on the remote, unless it moved since planning: 0, or 1 when the delete failed."""
    try:
        _delete_unmoved(o_r, bname, sha, why, now)
    except Exception as e:
        print(f"    delete failed: {e}")
        return 1
    return 0


def _delete_unmoved(o_r: str, bname: str, sha: str, why: str, now: float) -> None:
    """Delete the remote branch bname unless it moved off `sha` since planning (said, kept); the deletion logged."""
    if forge_branch_sha(o_r, bname) != sha:
        print("    moved since planning; kept")
        return
    forge_delete_branch(o_r, bname)
    log_deletion("remote-branch", o_r, bname, sha, why, now)


def remove_planned_worktree(repo: str, name: str, main: str, path: str, sha: str, why: str, now: float) -> tuple[bool, bool]:
    """(removed, refused) of a planned worktree removal. Re-verified right before acting; `git worktree remove` (no
    --force) refuses dirty trees itself. A run over many repos takes minutes (2026-11-22: 30, killed by upkeep's bound), so
    the plan's lock and cwd reads are taken again here: a tree a process entered or locked since planning is kept."""
    if git(repo, "-C", path, "rev-parse", "HEAD").strip() != sha or not merged_reason(repo, sha, main):
        print("    changed since planning; kept")
        return False, False
    busy_now = still_in_use(repo, path)
    if busy_now:
        print(f"    {busy_now} since planning; kept")
        return False, False
    r = git(repo, "worktree", "remove", path, check=False)
    if r.returncode != 0:
        print(f"    worktree remove refused: {r.stderr.strip()}")
        return False, True
    log_deletion("worktree", name, path, sha, why, now)
    return True, False


def delete_removed_branch(repo: str, name: str, branch: str, sha: str, why: str, now: float) -> int:
    """The removed worktree's branch deleted, unless protected or checked out in another worktree: 1 when git refused."""
    if branch in PROTECTED_BRANCHES:
        return 0
    if f"refs/heads/{branch}" in {w.get("branch") for w in worktrees(repo)}:
        print(f"    branch {branch} checked out elsewhere; kept")
        return 0
    r = git(repo, "update-ref", "-d", f"refs/heads/{branch}", sha, check=False)
    if r.returncode == 0:
        log_deletion("branch", name, branch, sha, why, now)
        print(f"    deleted branch {branch} ({sha[:10]})")
        return 0
    print(f"    branch {branch} not deleted: {r.stderr.strip()}")
    return 1
