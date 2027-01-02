# agentctl, part `worktreeclose`: a worktree closed or freed: removed when placed, unused and landed, its holding processes told or stopped
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from agentctl.core import PROTECTED_BRANCHES, git, remote
from agentctl.procs import busy_pids, process_cwds, ps
from agentctl.deletions import log_deletion
from agentctl.onmain import landed_state
from agentctl.generated import without_step_commits
from agentctl.worktrees import merged_reason, worktrees


CLAUDE_SESSION = re.compile(r"(\S*/)?claude(\s|$)")  # matched at the command's start: a shell naming claude is no session


def ancestry_to_session(table: list[tuple[int, int, str, str]], pid: int) -> tuple[set[int], int | None]:
    """(`pid` and its parents below the Claude session it runs under, that session's pid or None) of the ps `table`."""
    rows = {p: (pp, command) for p, pp, _e, command in table}
    chain: set[int] = set()
    at: int | None = pid
    while at and at not in chain:
        parent, command = rows.get(at, (None, ""))
        if CLAUDE_SESSION.match(command):
            return chain, at
        chain.add(at)
        at = parent
    return chain, None


def own_ancestry() -> set[int]:
    """This process and its parents (the agent's shell is in the worktree it lands from), up to its Claude session: a
    session outlives its land, and one living in the worktree loses its hooks and its cwd with it (2027-01-02)."""
    return ancestry_to_session(ps(), os.getpid())[0]


def session_living_in(wt: str) -> int | None:
    """The pid of the Claude session this process runs under when its own cwd is in wt, else None."""
    session = ancestry_to_session(ps(), os.getpid())[1]
    return session if session in busy_pids(process_cwds(), os.path.realpath(wt)) else None


class WorktreeClosing:
    """Closing the worktree land ran from, a method per stage; each returns why the worktree is KEPT, or None to go on."""

    def __init__(self, wt: str, now: float) -> None:
        self.wt, self.now = os.path.realpath(wt), now
        self.root = self.head = self.main = self.message = ""
        self.branch: str | None = None

    def placed(self) -> str | None:
        """It is a linked worktree of a repository, unlocked, on no protected branch."""
        try:
            trees = worktrees(self.wt)
        except RuntimeError as e:
            return str(e)
        self.root = os.path.realpath(trees[0]["worktree"])
        if self.wt == self.root:
            return "the root checkout is never closed"
        me = next((t for t in trees if os.path.realpath(t["worktree"]) == self.wt), None)
        if me is None:
            return f"not a worktree of {self.root}"
        if "locked" in me:
            return "locked"
        self.branch = (me.get("branch") or "").removeprefix("refs/heads/") or None
        return f"on {self.branch}" if self.branch in PROTECTED_BRANCHES else None

    def unused(self) -> str | None:
        """No other process is in it and its tree is clean."""
        mine, wt = own_ancestry(), self.wt
        busy = [p for p, c in process_cwds().items() if p not in mine and (c == wt or c.startswith(wt + "/"))]
        if busy:
            return f"in use by pid {busy[:3]}"
        dirty = git(wt, "status", "--porcelain", "--untracked-files=all", check=False)
        if dirty.returncode or dirty.stdout.strip():
            return f"the tree is not clean ({len(dirty.stdout.splitlines())} changed/untracked)"
        return None

    def landed(self) -> str | None:
        """Every commit of its own is on origin's main (git cherry)."""
        git(self.wt, "fetch", "--quiet", remote(), "main", check=False)
        self.main = f"refs/remotes/{remote()}/main"
        self.head = git(self.wt, "rev-parse", "HEAD").strip()
        state = landed_state(self.wt, self.main, self.head)
        if state.unknown:  # kept: nothing proves it landed
            return f"git cherry could not compare it with {remote()}/main"
        left = without_step_commits(self.wt, state.left)  # a carry the pick dropped is moot (generated.py)
        owes = left or not (state.landed or state.left)  # nothing to compare is not "landed"
        return f"{len(left)} commit(s) not on {remote()}/main" if owes else None

    def removed(self) -> str | None:
        """Remove the worktree and its branch (the message says what), unless git refuses."""
        why = merged_reason(self.root, self.head, self.main) or "nothing of its own left"
        r = git(self.root, "worktree", "remove", self.wt, check=False)
        if r.returncode:
            return f"git worktree remove refused: {r.stderr.strip()[:200]}"
        log_deletion("worktree", os.path.basename(self.root), self.wt, self.head, f"closed after WATCH OK: {why}", self.now)
        msg = f"closed worktree {self.wt}"
        branch = self.branch
        if branch and f"refs/heads/{branch}" not in {t.get("branch") for t in worktrees(self.root)}:
            if git(self.root, "update-ref", "-d", f"refs/heads/{branch}", self.head, check=False).returncode == 0:
                log_deletion("branch", os.path.basename(self.root), branch, self.head, f"closed after WATCH OK: {why}", self.now)
                msg += f" and branch {branch}"
        self.message = msg + f" ({why})"
        return None


def close_worktree(wt: str, now: float) -> str:
    """Remove the worktree land ran from and its local branch, when proven merged. Returns one line saying what."""
    closing = WorktreeClosing(wt, now)
    kept = closing.placed() or closing.unused() or closing.landed() or closing.removed()
    return f"worktree {closing.wt} kept: {kept}" if kept else closing.message


