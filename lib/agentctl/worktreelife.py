# agentctl, part `worktreelife`: a worktree's life: made fresh off main, the guard that puts it back on every exit, and retired when its fixer stops -- its uncommitted diff, untracked files and unmerged commits archived under the state dir, then the tree removed and its branch deleted (only after the archive is written)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import shutil
from typing import Any, Literal, NamedTuple, Optional
from agentctl.timefmt import iso_at
from agentctl.core import print_error, git, git_ok, remote
from agentctl.paths import state_root
from agentctl.deletions import log_deletion
from agentctl.waitingdir import waiting_state
from agentctl.treeplace import tree_path
from agentctl.worktrees import deletable_branch, mark_internal, worktrees


class TreeState(NamedTuple):
    """What a linked worktree holds: its clone, HEAD, branch, `git status` text and whether it has commits past main."""
    root: str
    head: str
    branch: str
    status: str
    unmerged: bool


def read_tree(wt: str) -> Optional[TreeState]:
    """wt's state, None when it is not a linked checkout of a clone."""
    common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False).stdout.strip()
    if not common.endswith("/.git"):
        return None
    return TreeState(
        os.path.dirname(common), git(wt, "rev-parse", "HEAD", check=False).stdout.strip(),
        git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip(),
        git(wt, "status", "--porcelain", "--untracked-files=all", check=False).stdout,
        has_commits_past_main(wt))


def has_commits_past_main(wt: str) -> bool:
    """Whether wt's HEAD has commits past <remote>/main (false when that ref is unknown)."""
    base = f"refs/remotes/{remote()}/main"
    return bool(git_ok(wt, "rev-parse", "--verify", "-q", base) and git(wt, "rev-list", "-1", f"{base}..HEAD", check=False).stdout.strip())


def archive_name(wt: str, stamp: str) -> str:
    return f"{os.path.basename(wt)}-{stamp.replace(':', '')}"


def write_archive(wt: str, dest: str, state: TreeState, why: str) -> None:
    """wt's state under dest: status.txt, uncommitted.diff, commits.patch (the commits past main), untracked/ files."""
    os.makedirs(os.path.join(dest, "untracked"))
    base = f"refs/remotes/{remote()}/main"
    write_texts(dest, (("status.txt", f"{why}\n{state.status}"),
                       ("uncommitted.diff", git(wt, "diff", "HEAD", "--binary", check=False).stdout),
                       ("commits.patch", git(wt, "diff", "--binary", f"{base}...HEAD", check=False).stdout)))
    copy_untracked(wt, dest, git(wt, "ls-files", "--others", "--exclude-standard", check=False).stdout.splitlines())


def write_texts(dest: str, texts: tuple[tuple[str, str], ...]) -> None:
    """Each (file name, text) written under dest."""
    for name, text in texts:
        with open(os.path.join(dest, name), "w") as f:
            f.write(text)


def copy_untracked(wt: str, dest: str, names: list[str]) -> None:
    """The untracked files `names` of wt copied under dest/untracked, their directories made."""
    for name in names:
        os.makedirs(os.path.dirname(os.path.join(dest, "untracked", name)), exist_ok=True)
        shutil.copy2(os.path.join(wt, name), os.path.join(dest, "untracked", name))


def remove_tree(wt: str, state: TreeState, checked_out: set[Any], why: str, now: float) -> Optional[str]:
    """Remove wt and delete its branch unless `checked_out` holds it (the deletions logged); git's refusal, else None."""
    r = git(state.root, "worktree", "remove", "--force", wt, check=False)
    if r.returncode:
        return str(r.stderr).strip()[:160]
    log_deletion("worktree", os.path.basename(state.root), wt, state.head, f"retired: {why}", now)
    delete_branch(state, checked_out, why, now)
    return None


def delete_branch(state: TreeState, checked_out: set[Any], why: str, now: float) -> None:
    """Delete the retired tree's branch (never a protected one, nor one another worktree has out: `checked_out`, the full
    refs the remaining worktrees hold) when it still points at the tree's head; logged."""
    if not deletable_branch(state.branch, checked_out):
        return
    if git(state.root, "update-ref", "-d", f"refs/heads/{state.branch}", state.head, check=False).returncode == 0:
        log_deletion("branch", os.path.basename(state.root), state.branch, state.head, f"retired: {why}", now)


def branches_out_elsewhere(trees: list[dict[str, Any]], wt: str) -> set[Any]:
    """The full refs the listed worktrees other than `wt` (a real path) have out."""
    return {t.get("branch") for t in trees if t.get("worktree") != wt}


def retire_worktree(wt: str, why: str, now: float) -> str:
    """A stopped fixer's worktree: archived under <state>/fixer-archive when it holds uncommitted work or unmerged commits,
    then removed with its branch. One line saying what; a tree that cannot be archived or removed is kept."""
    state = read_tree(wt) if os.path.isdir(wt) else None
    if state is None:
        return f"worktree {wt} not retired: not a linked checkout (or already gone)"
    dest = os.path.join(state_root("fixer-archive"), archive_name(wt, iso_at(now)))
    archived = ""
    if state.status.strip() or state.unmerged:
        try:
            write_archive(wt, dest, state, why)
        except OSError as e:
            return f"worktree {wt} kept: archive failed ({e})"
        archived = f"; archived to {dest}"
    refused = remove_tree(wt, state, branches_out_elsewhere(worktrees(state.root), os.path.realpath(wt)), why, now)
    return f"worktree {wt} kept: git worktree remove refused: {refused}{archived}" if refused else f"worktree {wt} removed{archived}"


def end_fixer_tree(wt: str, gave_up: bool, why: str, now: float) -> None:
    """A red fixer ended. When it gave up or was stopped its tree is archived and removed with its branch -- unless it holds
    commits not on main, where the next fixer of the red continues (FIXER CONTINUITY); a tree left is agentctl's litter,
    never a fixer or owner."""
    state = read_tree(wt) if gave_up and os.path.isdir(wt) else None
    if retirable(state):
        retire_worktree(wt, why, now)
    mark_internal(wt)  # a removed tree's tag is pruned by maintain


def retirable(state: Optional[TreeState]) -> bool:
    """Whether an ended fixer's tree may be retired: it is a linked checkout and holds no commits past main (FIXER CONTINUITY)."""
    return state is not None and not state.unmerged


def fresh_worktree(repo: str, kind: str, num: Any) -> tuple[str | None, str | None]:
    """A fresh <clone>-wt-<kind>-<run>[-n] (on the no-log volume when it is there: treeplace) off <remote>/main (its branch named the same): (path, None) or (None, why).
    A blame probe's (kind blame/...) and a red fixer's (kind red) worktree alike."""
    _d, clone, _w = waiting_state(repo)
    wt, branch, n = tree_path(clone, f"wt-{kind}-{num}"), f"{kind}-{num}", 1
    while os.path.exists(wt) or git_ok(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}"):
        n += 1
        wt, branch = tree_path(clone, f"wt-{kind}-{num}-{n}"), f"{kind}-{num}-{n}"
    git(repo, "worktree", "prune", check=False)
    git(repo, "fetch", "--quiet", remote(), "main", check=False)
    r = git(repo, "worktree", "add", "-q", "-b", branch, wt, f"{remote()}/main", check=False)
    if r.returncode != 0:
        return None, f"git worktree add failed ({r.stderr.strip()[:160]})"
    return wt, None


# EVERY EXIT PUTS THE WORKTREE BACK (2026-11-20, the owner: "fix agentctl issues structurally"; 11 closed issues were a
# path that left state behind: a NOT LANDED with its rebase in progress, a stash never restored, a hook left running, a
# lease held 20 min after its land was gone). Two guards, one for each way out:
# - exit_guard(): SIGTERM, SIGHUP and SIGINT raise Interrupted inside the block (a BaseException), so every `finally`
#   and context exit above it runs -- the stash restored, the landing lease released, a child group ended
#   (run_watched) -- where Python's default would have died mid-step with none of them;
# - WorktreeGuard(repo): what a command started in a worktree and left unfinished -- a rebase, cherry-pick, revert or
#   merge in progress -- is aborted on every exit (an error, a signal, a timeout, a return), and the branch it was on is
#   checked out again if it left HEAD detached; an operation already in progress when it began is the agent's, never
#   touched. Used by land (its rebase, its stash, its lease), the blame and fallback reverts and the check tree's picks.
GIT_IN_PROGRESS = (("rebase-merge", "rebase"), ("rebase-apply", "rebase"), ("CHERRY_PICK_HEAD", "cherry-pick"),
                   ("REVERT_HEAD", "revert"), ("MERGE_HEAD", "merge"))
GIT_PATH_ARGS = tuple(x for marker, _n in GIT_IN_PROGRESS for x in ("--git-path", marker))


def git_in_progress(repo: str) -> set[str]:
    """The git operations in progress in worktree repo: {name} of rebase / cherry-pick / revert / merge."""
    paths = git(repo, "rev-parse", "--path-format=absolute", *GIT_PATH_ARGS, check=False).stdout.splitlines()
    return {name for name, path in markers_named(paths) if os.path.exists(path)}


def markers_named(paths: list[str]) -> list[tuple[str, str]]:
    """(operation, path) for each marker whose `--git-path` answer is not blank, in GIT_IN_PROGRESS's order."""
    return [(name, p.strip()) for (_m, name), p in zip(GIT_IN_PROGRESS, paths) if p.strip()]


def current_branch(repo: str) -> str | None:
    """The branch checked out in repo, None for a detached HEAD."""
    return git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip() or None


class WorktreeGuard:
    """`with WorktreeGuard(repo):` -- on every exit, the operations started inside and left in progress are aborted and
    a branch left for a detached HEAD is checked out again (EVERY EXIT PUTS THE WORKTREE BACK, above)."""

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def __enter__(self):
        self.before = git_in_progress(self.repo)
        self.branch = current_branch(self.repo)
        return self

    def __exit__(self, *exc: object) -> Literal[False]:
        try:
            self.abort_left_in_progress()
            lost = lost_branch(self.branch, current_branch(self.repo))
            if lost:
                self.checkout_when_settled(lost)
        except Exception as e:  # a guard never hides the exit it guards
            print_error(f"agentctl: could not put {self.repo} back ({str(e)[:160]})")
        return False

    def abort_left_in_progress(self) -> None:
        """Abort each operation started inside the block and left in progress."""
        for op in sorted(git_in_progress(self.repo) - self.before):
            self.abort(op)

    def abort(self, op: str) -> None:
        """Abort the operation `op` left in progress, and say so."""
        r = git(self.repo, op, "--abort", check=False)
        if r.returncode and op == "rebase":  # a rebase-apply left by `git am`
            git(self.repo, "am", "--abort", check=False)
        print_error(f"agentctl: aborted the {op} it left in progress in {self.repo}")

    def checkout_when_settled(self, branch: str) -> None:
        """Check `branch` out again, unless an operation is still in progress (its abort failed)."""
        if not git_in_progress(self.repo):
            git(self.repo, "checkout", "-q", branch, check=False)


def lost_branch(before: str | None, now: str | None) -> str | None:
    """The branch a block that began on `before` left for a detached HEAD (`now` is no branch), else None."""
    return before if before and now is None else None
