# agentctl, part `sweepremote`: the sweep's remote branches: those proven merged into main deleted, the others listed and kept
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.core import git, remote
from agentctl.gitrepo import commit_known, commit_time
from agentctl.repos import slug
from agentctl.deletions import SWEEP_KEEP_REMOTE, delete_remote_branch, log_deletion
from agentctl.worktrees import merged_reason


class RemoteBranchSweep:
    """The remote branches of one repository for the sweep (lines appended to `out`); `main` is set once its fetch is
    done, `now_` ages git times: the real world's."""

    def __init__(self, repo: str, dry: bool, out: list[str], now_: float) -> None:
        self.repo, self.dry, self.out, self.now_ = repo, dry, out, now_
        self.main, self.o_r = "", ""

    def branches(self) -> None:
        for line in git(self.repo, "ls-remote", "--heads", remote()).splitlines():
            sha, ref = line.split()
            b = ref.removeprefix("refs/heads/")
            if b in SWEEP_KEEP_REMOTE or b.startswith("measure/"):
                continue  # measure/* is `agentctl cleanup`'s, by its runs
            self.branch(b, sha)

    def branch(self, b: str, sha: str) -> None:
        repo, out = self.repo, self.out
        if not commit_known(repo, sha):
            git(repo, "fetch", "--quiet", remote(), b, check=False)
        why = commit_known(repo, sha) and merged_reason(repo, sha, self.main)
        if not why:
            t = int(commit_time(repo, sha) or self.now_)
            out.append(f"  unmerged remote branch {b}: tip {sha[:10]}, {int((self.now_ - t) / 86400)} d old (listed, kept)")
        elif self.dry:
            out.append(f"  would delete remote branch {b} {sha[:10]}: {why}")
        else:
            self.delete_remote(b, sha, why, self.now_)

    def delete_remote(self, b: str, sha: str, why: str, now: float) -> None:
        try:
            self.o_r = self.o_r or slug(self.repo)
            delete_remote_branch(self.repo, self.o_r, b, sha)
            log_deletion("remote-branch", self.o_r, b, sha, f"sweep: {why}", now)
            self.out.append(f"  deleted remote branch {b} {sha[:10]}: {why}")
        except Exception as e:
            self.out.append(f"  remote branch {b} not deleted: {e}")
