# agentctl, part `landstash`: `agentctl land`'s signal guard and its named stash
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import threading
from types import FrameType
from typing import Sequence
from agentctl.govpool import contextlib
from agentctl.core import git, print_error
from agentctl.sbtprocess import signal


class Interrupted(BaseException):
    """A signal received inside exit_guard: unwinds like an exception, so every cleanup on the way runs."""


@contextlib.contextmanager
def exit_guard(signals: Sequence[int] = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)):
    """SIGTERM / SIGHUP / SIGINT raise Interrupted inside the block (main thread only; elsewhere a no-op)."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def raise_it(sig: int, _frame: FrameType | None):
        raise Interrupted(signal.Signals(sig).name)

    saved = {sg: signal.signal(sg, raise_it) for sg in signals}
    try:
        yield
    finally:
        for sg, h in saved.items():
            signal.signal(sg, h)


class Stash:
    """A NAMED stash (git's stash list is shared by every worktree of a clone): found again by its own sha, never by
    position, and restored exactly once."""

    def __init__(self, repo: str, now: float) -> None:
        self.repo, self.name = repo, f"agentctl-land-{os.getpid()}-{int(now)}"
        self.sha: str | None = None

    def save(self) -> str:
        """Stash the work tree under this name: the stash's sha."""
        git(self.repo, "stash", "push", "--include-untracked", "-m", self.name)
        for line in git(self.repo, "stash", "list", "--format=%H %gs").splitlines():
            sha, _, msg = line.partition(" ")
            if msg.endswith(self.name):
                self.sha = sha
                return sha
        raise RuntimeError(f"stash {self.name} not found after saving it")

    def restore(self):
        if not self.sha:
            return True
        r = git(self.repo, "stash", "apply", "--index", self.sha, check=False)
        if r.returncode != 0:
            r = git(self.repo, "stash", "apply", self.sha, check=False)
        if r.returncode != 0:
            print_error(f"could not re-apply stash {self.name} ({self.sha[:10]}): {r.stderr.strip()[:200]}; it is kept: "
                f"`git stash list | grep {self.name}`")
            return False
        for i, line in enumerate(git(self.repo, "stash", "list", "--format=%H").splitlines()):
            if line.strip() == self.sha:
                git(self.repo, "stash", "drop", f"stash@{{{i}}}", check=False)
                break
        self.sha = None
        return True
