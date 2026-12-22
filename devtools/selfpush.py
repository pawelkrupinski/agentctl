#!/usr/bin/env python3
"""devtools/selfpush.py [--wait SECONDS]: push this agentctl worktree's HEAD to origin main; the slow suite runs OUTSIDE the lock.

Several agents push agentctl at once and the pre-push hook's full suite takes 15-25 min. It used to run while the one
push lock was held, so N queued pushes took N x 20 min (2026-12-03: nine queued, one holder 3 h). Now:
  1. no lock: fetch, rebase onto origin/main, run the suite (a dry-run push runs the hook, which records the tree's
     marker -- an HMAC under a private key, devtools/suitemark.py -- when everything passed);
  2. the push lock (an flock under ~/.cache, waiting costs nothing): fetch, rebase onto origin/main, prepush-check (no file reverted to an older
     main, none deleted without `Retires:`), push. The hook skips its suite when the tree has a marker. Main unmoved: the same tree, pushed at once. Main moved only in files
     the change does not touch: the marker carries to the rebased tree (a rebase of disjoint files is the tested tree
     plus main's own, already passed, commits; tests.yml on main still runs everything). Main moved in files the change
     touches: the hook runs the suite again under the lock.
The lock is held for seconds, not a suite. A rebase conflict is aborted and no push is made. The hook's steps wait for
governor cores up to 30 min (a refusal past that is load, not a failure). $AGENTCTL_PUSH_LOCK overrides the lock file
(its directory holds the markers); the hook's hint is silenced by AGENTCTL_SELFPUSH=1, which this tool sets.

Once pushed it also fast-forwards the LIVE checkout this worktree belongs to (agentctl's ~/bin) to the pushed commit, the
one the pre-push hook's suite just proved green (devtools -> lib/agentctl/binfollow.py: only a fast-forward, only a clean
tree on main; otherwise it says so and leaves it, the sync loop's own follow tells the inbox)."""
import argparse
import os
import subprocess
import sys
import time
from typing import Mapping

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # suitemark sits beside this file, however it is loaded
import suitemark  # noqa: E402
from agentctl.clock import Clock  # noqa: E402
from agentctl.filelock import FileLock  # noqa: E402
from agentctl.binfollow import follow_commit, follow_words  # noqa: E402
from agentctl.gitrepo import SubprocessGitRepo  # noqa: E402
from agentctl.procrunner import ProcessRunner  # noqa: E402
from agentctl.prepushcheck import check_range  # noqa: E402

REPORT_EVERY = 30  # s between "waiting for the push lock" lines


def git(*args: str, check: bool = False, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], text=True, check=check, capture_output=capture)


def rebase_in_progress() -> bool:
    """A rebase stopped on a conflict (and so can be aborted); a rebase git refused to start has nothing to abort."""
    paths = git("rev-parse", "--git-path", "rebase-merge", "--git-path", "rebase-apply", capture=True).stdout.splitlines()
    return any(os.path.isdir(p) for p in paths)


def live_checkout() -> str:
    """The main worktree of this repository: the live ~/bin the worktrees were made from."""
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir", capture=True).stdout.strip()
    return os.path.dirname(common)


def follow_live(pushed: str) -> None:
    """Fast-forward the live checkout to the pushed commit (green: the hook's suite ran on exactly this tree); says what it did."""
    try:
        words = follow_words(follow_commit(SubprocessGitRepo(live_checkout(), ProcessRunner()), pushed))
    except Exception as e:  # the push stands whatever this does
        words = f"~/bin NOT advanced -- {e}"
    print(f"selfpush: {words}")


def lock_path(environ: Mapping[str, str]) -> str:
    return environ.get("AGENTCTL_PUSH_LOCK") or os.path.expanduser("~/.cache/agentctl/selfpush.lock")


def take_lock(wait: float, path: str) -> FileLock | None:
    """The push lock, held, or None after `wait` seconds; prints who it waits behind every 30 s."""
    next_report = [0.0]

    def report(waited: float) -> None:
        if waited >= next_report[0]:  # once per REPORT_EVERY, never skipped for the loop's drift, never repeated
            print(f"selfpush: waiting for the push lock ({int(waited)} s; another push holds it)", flush=True)
            next_report[0] = waited + REPORT_EVERY

    lock = FileLock(path, timeout=wait, clock=Clock(), on_wait=report, poll=1.0)
    return lock if lock.acquire() else None


def stale_problems(repo: str, main_ref: str = "origin/main") -> list[str]:
    """Why the rebased HEAD must not be pushed: prepush-check's own rule (the one `agentctl land` holds movies' pushes to),
    with no allowance: ANY file the push would give back to an older main version (a stale tree, a squash) or delete
    without a `Retires: <path>` trailer refuses it (2026-12-03: 355251d3 deleted six modules a sibling had landed)."""
    return check_range(repo, main_ref, "HEAD", [], 0)


def rev(*args: str) -> str:
    return git("rev-parse", *args, capture=True).stdout.strip()


def changed(a: str, b: str) -> set[str]:
    return set(git("diff", "--name-only", "--no-renames", a, b, capture=True).stdout.split("\n")) - {""}


def refuse(why: str) -> int:
    print(f"selfpush: NOT PUSHED -- {why}")
    return 1


def sync_with_main() -> int:
    """Fetch, rebase onto origin/main and hold the result to prepush-check: 0 when HEAD may be pushed, else 1 (said);
    a conflict is aborted so the tree is as it was. Runs in both phases: the check that counts is the one under the lock."""
    if git("fetch", "-q", "origin", "main").returncode:
        return refuse("git fetch origin main failed")
    if git("status", "--porcelain", "--untracked-files=no", capture=True).stdout.strip():
        return refuse("the tree has uncommitted changes (a rebase refuses them): commit or stash them, then run this again")
    if git("rebase", "origin/main").returncode:
        if rebase_in_progress():
            git("rebase", "--abort")
        return refuse("the rebase onto origin/main conflicts (aborted, the tree is as it was); rebase by hand, then run this again")
    problems = stale_problems(os.getcwd())
    if problems:
        return refuse("prepush-check refused:\n  " + "\n  ".join(problems))
    return 0


def run_suite_unlocked() -> tuple[int, str, set[str]]:
    """Phase 1, no lock: rebase onto the current main and run the hook's suite on that tree (a dry-run push runs the
    hook, which records the tree's marker on a pass). Returns (status, main's sha it was run over, the files the change touches)."""
    status = sync_with_main()
    if status:
        return status, "", set()
    base = rev("origin/main")
    own = changed(base, "HEAD")
    print(f"selfpush: running the suite on tree {rev('HEAD^{tree}')[:12]} over main {base[:12]} before taking the push lock", flush=True)
    if git("push", "--dry-run", "-q", "origin", "HEAD:main").returncode:
        return refuse("the suite (pre-push hook) refused the change; read the output above"), base, own
    return 0, base, own


def push_under_lock(base: str, tested_tree: str, own: set[str], directory: str) -> int:
    """Phase 2, lock held: fetch, rebase, push. Main unmoved since the suite ran (same tree), or moved only in files the
    change does not touch (devtools/suitemark.py `carry`): the hook finds the marker and skips the suite. Otherwise the
    hook runs it again here, correct and slow."""
    status = sync_with_main()
    if status:
        return status
    tip, tree = rev("origin/main"), rev("HEAD^{tree}")
    if tree != tested_tree and suitemark.carry(directory, tested_tree, tree, own, changed(base, tip)):
        print(f"selfpush: main moved in files this change does not touch: the suite's pass carries to tree {tree[:12]}")
    elif tree != tested_tree:
        print("selfpush: main moved in files this change touches: the suite runs again under the lock")
    if git("push", "origin", "HEAD:main").returncode:
        return refuse("the push was refused (the hook, or main moved under the lock: a push that skipped this tool). "
                      "Not retried; read the output above, then run this again")
    print("selfpush: PUSHED " + rev("--short", "HEAD"))
    follow_live(rev("HEAD"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--wait", type=float, default=3 * 3600, help="give up waiting for the lock after this long")
    wait = ap.parse_args().wait
    directory = suitemark.marker_dir(os.environ)
    os.environ["AGENTCTL_SELFPUSH"] = "1"
    os.environ["AGENTCTL_SUITE_RECORD"] = "1"
    status, base, own = run_suite_unlocked()
    if status:
        return status
    tested_tree = rev("HEAD^{tree}")
    held = take_lock(wait, lock_path(os.environ))
    if held is None:
        return refuse("timed out waiting for the push lock")
    started = time.monotonic()
    try:
        return push_under_lock(base, tested_tree, own, directory)
    finally:
        held.release()
        print(f"selfpush: the push lock was held {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    sys.exit(main())
