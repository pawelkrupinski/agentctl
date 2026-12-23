# agentctl, part `watchland`: watching a landed sha: the claim taken or awaited, the watch run here, the verdict ending the worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Sequence
from agentctl.watchknobs import knob_watch_timeout
from agentctl.repos import slug
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.redfixes import fixes_of
from agentctl.landwatch import WATCH, watch_outcome
from agentctl.worktreeclose import close_worktree
from agentctl.watchclaim import WatchClaim
from agentctl.watchloop import watch_unclaimed


def landed_fixes(repo: str, sha: str, fixes: Sequence[str], store: Any, *, runs: RunsReader, inbox: InboxSink) -> list[str]:
    """The runs named to verify: the caller's and the sha's own Fixes-Red trailers (those alone when they cannot be read)."""
    try:
        return sorted(set(fixes) | fixes_of(repo, [sha], store, runs=runs, inbox=inbox))
    except Exception:
        return sorted(set(fixes))


def decided_by_follower(sha: str, it: dict[str, Any]) -> int:
    """Another follower's verdict, read from the watch item and printed."""
    print((it.get("data") or {}).get("verdict") or f"WATCH {watch_outcome(it).upper()}: {sha[:10]} (its watch item's verdict)",
          flush=True)
    return {"ok": 0, "red": 3}[watch_outcome(it)]


def watch_landed(repo: str, sha: str, pushed_at: float | None, clock: TimeSource, store: Any, o_r: str | None = None,
                 close: str | None = None, fixes: Sequence[str] = (), *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> int:
    """Watch Main and the convergence for a landed sha. 0 green (or nothing to watch), 3 red, 2 could not tell. OWNED
    (one watcher per sha; on agentctl's new code it re-execs as `agentctl watch`). fixes: the runs the landed commits'
    `Fixes-Red:` trailers name (the sha's own are read here too): each is verified against the new run (FIX OK / FIX
    FAILED, to the inbox)."""
    o_r = o_r or slug(repo)
    flows = WATCH.get(o_r)
    if not flows:
        print(f"watch: no CI watched for {o_r} (only movies' Main and convergence are)")
        return 0
    pushed_at = pushed_at or clock.time()
    fixes = landed_fixes(repo, sha, fixes, store, runs=runs, inbox=inbox)
    claim = WatchClaim(store, repo, sha, pushed_at, o_r, clock, close, runs=runs)
    how, it = claim.look()
    if how == "theirs":
        how, it = claim.wait_theirs(it)
    if how == "theirs":  # still another follower's at our bound
        print(f"WATCH UNKNOWN: {sha[:10]} is watched by {(it.get('data') or {}).get('followed_by')}, undecided after "
              f"{int(knob_watch_timeout() // 60)} min; check `agentctl ci-why` later", flush=True)
        return 2
    rc = decided_by_follower(sha, it) if how == "decided" else \
        watch_unclaimed(repo, sha, pushed_at, clock, store, o_r, flows, how, claim, close, fixes, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)
    if rc == 0 and close:
        print(close_worktree(close, clock.time()), flush=True)
    return rc


