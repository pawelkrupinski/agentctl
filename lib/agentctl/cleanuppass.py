# agentctl, part `cleanuppass`: one `agentctl cleanup` pass: repos fetched, merged worktrees and finished measure branches removed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import sys
from typing import Any
from agentctl.clock import stopwatch
from agentctl.ports import TimeSource
from agentctl.tickknobs import knob_cleanup_remove_reserve
from agentctl.core import REPOS, git, print_error, remote, dir_exists
from agentctl.procs import process_cwds
from agentctl.paths import scratch
from agentctl.treereview import cleanup_left, plan_worktrees
from agentctl.boundedfetch import bounded_fetch
from agentctl.cleanupmeasure import sweep_measure_branches
from agentctl.treereview import delete_removed_branch, remove_planned_worktree


def cmd_cleanup(a: Any, clock: TimeSource) -> int:
    return CleanupPass(a, clock).run()


class CleanupPass:
    """One `agentctl cleanup`: each repo fetched, its merged worktrees (and their branches) removed, its finished
    measure branches deleted; dry unless executed. Its state: the exit code, each repo's time, what the deadline left,
    and a stalled remote (one wait, not one per repo)."""

    def __init__(self, a: Any, clock: TimeSource) -> None:
        self.a, self.clock = a, clock
        self.dry = a.dry_run or (sys.stdin.isatty() and not a.execute)
        self.watch = stopwatch(getattr(a, "deadline", None))
        self.reserve = knob_cleanup_remove_reserve()
        self.cwds = process_cwds()
        self.rc = 0
        self.took: list[str] = []
        self.stopped: list[str] = []
        self.net_down: str | None = None

    def run(self) -> int:
        print(f"agentctl cleanup ({'DRY RUN' if self.dry else 'EXECUTE'}); log: "
              f"{os.path.join(scratch(), 'agentctl-deleted.log')}")
        for repo in self.a.repo or REPOS:
            self._repo(os.path.abspath(os.path.expanduser(repo)))
        if self.stopped:
            print(f"cleanup: stopped at its {self.a.deadline:g} s deadline: {len(self.stopped)} left for the next pass "
                  f"({', '.join(self.stopped[:3])}{', ...' if len(self.stopped) > 3 else ''})")
        print(f"cleanup: {self.watch.elapsed():.0f} s ({'; '.join(self.took) or 'no repo'})")
        return self.rc

    def _repo(self, repo: str) -> None:
        name = os.path.basename(repo)
        if not dir_exists(repo):
            return
        if cleanup_left(self.watch) <= 0:
            self.stopped.append(f"repo {name}")
            return
        if self.net_down:
            print_error(f"{name}: not fetched -- {self.net_down}; skipping repo")
            self.rc = 1
            return
        t_repo = stopwatch()
        main = self._fetched_main(repo, name)
        if main is None:
            return
        print(f"\n== {name} ({remote()}/main {main[:10]})")
        for row in plan_worktrees(repo, main, self.a.min_age_hours, self.cwds, self.a.include_caches, self.watch):
            self._worktree(repo, name, main, *row)
        self.took.append(f"{name} {t_repo.elapsed():.0f} s")
        self._remote(repo, name)

    def _remote(self, repo: str, name: str) -> None:
        """The repo's finished measure branches on the forge (unless --no-remote)."""
        if not self.a.no_remote:
            self.rc = sweep_measure_branches(repo, name, self.dry, self.a.verbose, self.clock.time()) or self.rc

    def _fetched_main(self, repo: str, name: str) -> str | None:
        """origin/main after the fetch (unless --no-fetch); None, told, when it failed: the repo is skipped."""
        try:
            if not self.a.no_fetch:
                f = bounded_fetch(repo, refs=("main",))
                if f is not True:
                    if str(f).startswith("timed out"):  # A STALLED REMOTE STALLS THEM ALL: one wait, not one per repo
                        self.net_down = f"{name}'s fetch {f}"
                    raise RuntimeError(f"fetch: {f}")
            return git(repo, "rev-parse", f"refs/remotes/{remote()}/main").strip()
        except RuntimeError as e:
            print_error(f"{name}: {e}; skipping repo")
            self.rc = 1
            return None

    def _worktree(self, repo: str, name: str, main: str, action: str, path: str, branch: Any, sha: str,
                  why: str) -> None:
        label = f"worktree {path} [{branch or 'detached'}] {sha[:10]}"
        if self._deadline_cut(action, path) or self._kept(action, label, why):
            return
        print(f"  {'would delete' if self.dry else 'delete'} {label}: {why}")
        if self.dry:
            return
        removed, refused = remove_planned_worktree(repo, name, main, path, sha, why, self.clock.time())
        self.rc = 1 if refused else self.rc
        if removed and branch:
            self.rc = delete_removed_branch(repo, name, branch, sha, why, self.clock.time()) or self.rc

    def _deadline_cut(self, action: str, path: str) -> bool:
        """The deadline stops the pass (or leaves no time to remove one): the path is left for the next one."""
        cut = action == "stop" or (action == "delete" and not self.dry and cleanup_left(self.watch) < self.reserve)
        if cut:
            self.stopped.append(path)  # never a removal begun that the deadline could cut in half
        return cut

    def _kept(self, action: str, label: str, why: str) -> bool:
        if action == "skip" and self.a.verbose:
            print(f"  keep   {label}: {why}")
        return action == "skip"
