# agentctl, part `landfollow`: `agentctl land`'s follow-up: the processor link and the watch after a land
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.paths import claude_session_id
from agentctl.ports import InboxSink, RunsReader
from agentctl.landwatch import start_watch
from agentctl.watchland import watch_landed
from agentctl.processorawait import await_entry


def wait_for_batch(repo: str, a: Any, clock: Any, store: Any, code_restart: dict[str, Any], *, inbox: InboxSink) -> Any:
    """--follow: the wait for the entry's batch to land (its sha and push time noted on the args); await_entry's exit code."""
    keep = getattr(a, "keep_worktree", False)
    rc, a.landed_sha, a.pushed_at = await_entry(repo, a.waiting["id"], clock, store, code_restart, close=None if keep else repo, inbox=inbox)
    return rc


def land_followed(repo: str, a: Any, rc: Any, clock: Any, store: Any, *, runs: RunsReader, code_restart: dict[str, Any], retired: dict[Any, Any],
                  missing_row_said: set[str], never_green_at: dict[Any, Any], inbox: InboxSink) -> Any:
    """What follows a land that returned rc: nothing for a change the processor lands, else (--follow) the wait for its
    batch and the watch of main's CI, or the watch item whose verdict goes to the inbox."""
    follow = getattr(a, "follow", False)
    if rc == 0 and a.waiting:
        if not follow:
            return 0  # the processor lands it; LANDED / NOT LANDED and the WATCH verdict go to `agentctl inbox`
        rc = wait_for_batch(repo, a, clock, store, code_restart, inbox=inbox)  # --follow: wait here for the batch, then watch
    if rc != 0 or not a.landed_sha or getattr(a, "no_watch", False):
        return rc
    # the watch of the landed push: its item, whose verdict goes to the inbox, or (--follow) main's CI watched here
    close = None if getattr(a, "keep_worktree", False) else repo
    if not follow:  # land ends at LANDED; its watch item's verdict goes to the inbox
        start_watch(store, repo, a.landed_sha, a.pushed_at, worktree=repo, close=close,
                    session=claude_session_id())
        print(f"watching {a.landed_sha[:10]}: its WATCH verdict goes to `agentctl inbox`", flush=True)
        return 0
    # the lock is free again: the next lander goes while this one watches main's CI; on WATCH OK the worktree it ran
    # from is closed when proven merged (close_worktree), unless --keep-worktree
    return watch_landed(repo, a.landed_sha, a.pushed_at, clock, store, close=close, fixes=getattr(a, "fixes", None) or (), runs=runs,
                        code_restart=code_restart, retired=retired, missing_row_said=missing_row_said, never_green_at=never_green_at, inbox=inbox)
