# agentctl, part `orphansweep`: the sweep of remote branches whose owner is gone: the branch reds that closed as orphans and the finished measure branches deleted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Callable
from agentctl.core import git, remote
from agentctl.forge import RUN_FIELDS
from agentctl.deletions import SWEEP_KEEP_REMOTE, delete_remote_branch, log_deletion
from agentctl.runowners import owner_gone, owner_of, owner_text
from agentctl.dispatchrecords import dispatch_for, dispatch_records, tracked_branch
from agentctl.ports import ItemStore, Run, RunsReader
from agentctl.caches import MainLooks


# -- an ORPHAN branch red closes itself (the owner, 2026-10-29: `branch reds: 3 → NOBODY` -- identity runs #2365, #2370,
# #2371 on measure/* branches whose worktrees were removed -- sat unassigned forever). The "branch-red" machine holds
# the ones that closed: orphaned (no owner, nothing on main to compare with; its measure/* branch is for `agentctl
# cleanup`) -> open again when its commit turns up in a worktree or an owner record (routed to that owner) -> gone when
# its branch is deleted or a newer run on it is green.
def branch_red_id(o_r: str, rid: object) -> str:
    return f"{o_r}#{rid}"


def orphaned_red(store: ItemStore | None, o_r: str, runs: list[Run] | None) -> str | None:
    """The why of a run of these whose branch red closed as an orphan (settle_branch_reds), else None."""
    for r in runs or []:
        try:
            it = store.item("branch-red", branch_red_id(o_r, r.get("databaseId"))) if store is not None else None
        except (Exception, SystemExit):
            return None
        if it and it["state"] == "orphaned":
            return it["data"].get("why") or "no owner"
    return None


def finished_runs(runs_for: Callable[[str], list[Run]], b: str, out: list[str]) -> list[Run] | None:
    """The runs of branch b when every one finished, else None (the branch is not swept); runs that could not be listed
    are said in `out`."""
    try:
        runs = runs_for(b)
    except (Exception, SystemExit) as e:
        out.append(f"  branch {b}: its runs unread ({str(e)[:100]}), kept")
        return None
    return None if any(r.get("status") != "completed" for r in runs) else runs


def gone_owner_what(repo: str, o_r: str, store: ItemStore | None, b: str, sha: str, runs: list[Run], *, looks: MainLooks) -> str | None:
    """What says branch b (head sha, its finished runs) has no owner left -- the owner gone, or its red closed as an
    orphan -- else None."""
    rec = owner_of(repo, store, b, (runs or [{}])[0] | {"headSha": sha}, looks=looks) if runs else dispatch_for(b)
    gone = owner_gone(rec)
    orphan = None if gone or rec else orphaned_red(store, o_r, runs)
    if not gone and not orphan:
        return None
    return (f"owner {owner_text(rec)} gone" if gone else f"its red closed as an orphan ({orphan})") \
        + f", {len(runs)} run(s) finished"


def sweep_gone_branch(repo: str, o_r: str, b: str, sha: str, what: str, dry: bool, out: list[str], now: float) -> None:
    """Say what happens to a branch whose owner is gone: measure/* ones are deleted (the standing OK: a finished
    measure/* branch), the rest are listed."""
    if not b.startswith("measure/"):
        out.append(f"  OWNER GONE branch {b} {sha[:10]}: {what} (listed, kept)")
    elif dry:
        out.append(f"  would delete OWNER GONE branch {b} {sha[:10]}: {what}")
    else:
        try:
            delete_remote_branch(repo, o_r, b, sha)
            log_deletion("remote-branch", o_r, b, sha, f"sweep: {what}", now)
            out.append(f"  deleted OWNER GONE branch {b} {sha[:10]}: {what}")
        except Exception as e:
            out.append(f"  OWNER GONE branch {b} not deleted: {e}")


def orphan_branches(repo: str, o_r: str, dry: bool, out: list[str], store: ItemStore | None,
                    runs_for: Callable[[str], list[Run]] | None = None, *, looks: MainLooks, ci_runs: RunsReader, now: float) -> list[str]:
    """The sweep's part: remote tracked branches whose owner is gone (worktree removed or pid dead), or whose branch red
    closed as an orphan (no owner at all), and whose runs all finished. measure/* ones are deleted (the standing OK: a
    finished measure/* branch); the rest are listed."""
    # listing: one branch's runs; a branch is swept only when every run listed finished (an unlisted older one is done)
    runs_for = runs_for or (lambda b: ci_runs.listed(o_r, "--branch", b, limit=20, fields=RUN_FIELDS))
    recorded = {r.get("branch") for r in dispatch_records() if r.get("branch")}
    found: list[str] = []
    for line in git(repo, "ls-remote", "--heads", remote(), check=False).stdout.splitlines():
        sha, ref = line.split()
        b = ref.removeprefix("refs/heads/")
        if not tracked_branch(b, recorded) or b in SWEEP_KEEP_REMOTE:
            continue
        runs = finished_runs(runs_for, b, out)
        what = runs is not None and gone_owner_what(repo, o_r, store, b, sha, runs, looks=looks)
        if what:
            found.append(b)
            sweep_gone_branch(repo, o_r, b, sha, what, dry, out, now)
    return found
