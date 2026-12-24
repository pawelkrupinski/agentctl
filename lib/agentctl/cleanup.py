# agentctl, part `cleanup`: cleanup and the lifecycle.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import os
from agentctl.clock import wall_epoch
from agentctl.core import PROTECTED_BRANCHES, git, remote, dir_exists
from agentctl.gitrepo import commit_time
from agentctl.repos import slug
from agentctl.worktrees import CACHE_TREES, gitdir_activity, merged_reason, worktrees
from agentctl.sweepremote import RemoteBranchSweep
from agentctl.boundedfetch import bounded_fetch
from agentctl.orphansweep import orphan_branches
from agentctl.caches import MainLooks
from agentctl.ports import RunsReader


class RepoSweep:
    """The sweep of one repository, a method per section of its report (lines appended to `out`)."""

    def __init__(self, repo: str, idle_days: float, dry: bool, out: list[str], store: Any, looks: MainLooks,
                 runs: RunsReader) -> None:
        self.repo, self.idle_days, self.dry, self.out, self.store, self.looks = repo, idle_days, dry, out, store, looks
        self.runs = runs
        self.name, self.now_ = os.path.basename(repo), wall_epoch()  # ages git times and mtimes: the real world's
        self.main = ""
        self.checked_out: set[str] = set()
        self.remote = RemoteBranchSweep(repo, dry, out, self.now_)

    def header(self) -> None:
        fetched = bounded_fetch(self.repo, "--prune")
        self.main = self.remote.main = f"refs/remotes/{remote()}/main"
        if fetched is not True:
            self.out.append(f"== {self.name}: fetch failed ({fetched}): from the last fetched state")
        self.out.append(f"== {self.name} ({remote()}/main {git(self.repo, 'rev-parse', self.main).strip()[:10]})")

    def idle_worktrees(self) -> None:
        idle = [line for line in map(self.idle_worktree, worktrees(self.repo)[1:]) if line]
        self.out += idle or [f"  no unmerged worktree idle more than {self.idle_days} d"]

    def idle_worktree(self, w: dict[str, Any]) -> str | None:
        """The report line of a linked worktree unmerged and idle too long, or None."""
        path, sha = w["worktree"], w.get("HEAD", "")
        branch = (w.get("branch") or "").removeprefix("refs/heads/")
        self.checked_out.add(branch)
        if not dir_exists(path) or path.startswith(CACHE_TREES) or merged_reason(self.repo, sha, self.main):
            return None
        tip = int(commit_time(self.repo, sha) or 0)
        days = (self.now_ - max(gitdir_activity(self.repo, path) or 0, tip)) / 86400
        if days <= self.idle_days:
            return None
        n = len(git(self.repo, "rev-list", f"{self.main}..{sha}").split())
        return f"  UNMERGED worktree {path} [{branch or 'detached'}]: {n} commit(s), idle {int(days)} d"

    def lonely_branches(self) -> None:
        for line in git(self.repo, "for-each-ref", "--format=%(refname:short) %(objectname) %(committerdate:unix)",
                        "refs/heads").splitlines():
            b, sha, t = line.split()
            if b in PROTECTED_BRANCHES or b in self.checked_out or merged_reason(self.repo, sha, self.main):
                continue
            days = (self.now_ - int(t)) / 86400
            if days > self.idle_days:
                self.out.append(f"  UNMERGED branch {b} (no worktree): tip {sha[:10]}, idle {int(days)} d")

    def orphans(self) -> None:
        self.out.append("== branches whose owner is gone (worktree removed or pid dead) and whose runs all finished")
        try:
            if not orphan_branches(self.repo, self.remote.o_r or slug(self.repo), self.dry, self.out, self.store, looks=self.looks,
                                  ci_runs=self.runs, now=self.now_):
                self.out.append("  none")
        except (Exception, SystemExit) as e:
            self.out.append(f"  could not list them ({str(e)[:160]})")


def sweep_repo(repo: str, idle_days: float, dry: bool, out: list[str], store: Any, looks: MainLooks, runs: RunsReader) -> None:
    sweep = RepoSweep(repo, idle_days, dry, out, store, looks, runs)
    sweep.header()
    sweep.idle_worktrees()
    sweep.lonely_branches()
    sweep.remote.branches()
    sweep.orphans()


