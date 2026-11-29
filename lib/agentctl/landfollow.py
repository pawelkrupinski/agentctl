# agentctl, part `landfollow`: `agentctl land`'s follow-up: the processor link and the watch after a land
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.paths import claude_session_id
from agentctl.landwatch import start_watch
from agentctl.processorlink import await_entry
from agentctl.watchtick import watch_landed
from agentctl.ciruns import CiRuns


def land_followed(repo: str, a: Any, rc: Any, clock: Any, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: CiRuns) -> Any:
    """What follows a land that returned rc: nothing for a change the processor lands, else (--follow) the wait for its
    batch and the watch of main's CI, or the watch item whose verdict goes to the inbox."""
    follow = getattr(a, "follow", False)
    if rc == 0 and a.waiting:
        if not follow:
            return 0  # the processor lands it; LANDED / NOT LANDED and the WATCH verdict go to `agentctl inbox`
        keep = getattr(a, "keep_worktree", False)  # --follow: wait here for the batch, then watch
        rc, a.landed_sha, a.pushed_at = await_entry(repo, a.waiting["id"], clock, store, code_restart,
                                                  close=None if keep else repo)
    if rc != 0 or not a.landed_sha or getattr(a, "no_watch", False):
        return rc
    return land_watched(repo, a, clock, store, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)


def land_watched(repo: str, a: Any, clock: Any, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: CiRuns) -> int:
    """The watch of the landed push: its item, whose verdict goes to the inbox, or (--follow) main's CI watched here."""
    close = None if getattr(a, "keep_worktree", False) else repo
    if not getattr(a, "follow", False):  # land ends at LANDED; its watch item's verdict goes to the inbox
        start_watch(store, repo, a.landed_sha, a.pushed_at, worktree=repo, close=close,
                    session=claude_session_id())
        print(f"watching {a.landed_sha[:10]}: its WATCH verdict goes to `agentctl inbox`", flush=True)
        return 0
    # the lock is free again: the next lander goes while this one watches main's CI; on WATCH OK the worktree it ran
    # from is closed when proven merged (close_worktree), unless --keep-worktree
    return watch_landed(repo, a.landed_sha, a.pushed_at, clock, store, close=close, fixes=getattr(a, "fixes", None) or (), code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)
